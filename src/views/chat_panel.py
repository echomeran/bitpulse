"""Chat UI shared by the AI tab and the per-article chat on the news screen."""

import asyncio
import logging

import flet as ft

import services.market_service as market_service
import services.news_service as news_service
from services.ai_service import ERR_UNREACHABLE, get_api_url, report_reply, stream_chat_message
from services.i18n import t

logger = logging.getLogger("bitpulse.chat")

MAX_STORED_TURNS = 8
NO_BACKEND_MESSAGE = "AI is being prepared for the mobile release. Please try again soon."


def markdown_style():
    body = ft.TextStyle(color=ft.Colors.WHITE, size=14)
    return ft.MarkdownStyleSheet(
        p_text_style=body,
        list_bullet_text_style=body,
        h1_text_style=ft.TextStyle(color=ft.Colors.WHITE, size=18, weight=ft.FontWeight.BOLD),
        h2_text_style=ft.TextStyle(color=ft.Colors.WHITE, size=16, weight=ft.FontWeight.BOLD),
        h3_text_style=ft.TextStyle(color=ft.Colors.WHITE, size=15, weight=ft.FontWeight.BOLD),
        a_text_style=ft.TextStyle(color=ft.Colors.BLUE_300, size=14),
        code_text_style=ft.TextStyle(color=ft.Colors.ORANGE_200, size=13),
        blockquote_text_style=ft.TextStyle(color=ft.Colors.GREY_300, size=14, italic=True),
    )


def create_chat_bubble(text, is_user):
    """Return (row, content_control); the control is updated in place while streaming.

    A Row leaves its children unbounded, so a bubble placed straight into one never wraps and
    long replies run off the screen. Splitting the row into a flexible spacer and a 4/5-wide
    column bounds the bubble while still letting short messages shrink to their content.
    """
    # The model answers in markdown, which reads as literal asterisks in a plain Text.
    label = (
        ft.Text(text, color=ft.Colors.WHITE, size=14, selectable=True)
        if is_user
        else ft.Markdown(
            text,
            selectable=True,
            shrink_wrap=True,
            soft_line_break=True,
            extension_set=ft.MarkdownExtensionSet.GITHUB_FLAVORED,
            md_style_sheet=markdown_style(),
        )
    )
    bubble = ft.Container(
        content=label,
        gradient=ft.LinearGradient(
            begin=ft.alignment.top_left,
            end=ft.alignment.bottom_right,
            colors=["#2563EB", "#1D4ED8"] if is_user else ["#0F172A", "#1E293B"],
        ),
        padding=ft.padding.all(14),
        border_radius=ft.border_radius.only(
            top_left=18,
            top_right=18,
            bottom_left=18 if is_user else 4,
            bottom_right=4 if is_user else 18,
        ),
        shadow=ft.BoxShadow(
            spread_radius=1,
            blur_radius=10,
            color=ft.Colors.with_opacity(0.15, ft.Colors.BLACK),
        ),
    )
    column = ft.Column(
        [bubble],
        expand=4,
        horizontal_alignment=ft.CrossAxisAlignment.END if is_user else ft.CrossAxisAlignment.START,
    )
    spacer = ft.Container(expand=1)
    row = ft.Row(controls=[spacer, column] if is_user else [column, spacer])
    return row, label


# Report reasons as the dialog shows them (English source text; the server gets the code).
REPORT_REASON_LABELS = {
    "wrong": "Wrong or misleading",
    "harmful": "Harmful or dangerous",
    "offensive": "Offensive",
    "other": "Something else",
}


def report_dialog(on_send) -> ft.AlertDialog:
    """Ask why before anything is sent, so a stray tap on "Report" reports nothing."""
    reasons = ft.RadioGroup(
        content=ft.Column(
            [ft.Radio(value=code, label=t(label)) for code, label in REPORT_REASON_LABELS.items()],
            spacing=0,
            tight=True,
        ),
    )
    send_button = ft.TextButton(t("Send"), disabled=True)
    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("Report this answer"), size=18, weight="bold"),
        content=ft.Column(
            [ft.Text(t("What is wrong with it?"), size=13, color=ft.Colors.GREY_400), reasons],
            tight=True,
            spacing=8,
        ),
        actions=[ft.TextButton(t("Cancel")), send_button],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    def choose(_):
        send_button.disabled = not reasons.value
        send_button.update()

    reasons.on_change = choose
    dialog.actions[0].on_click = lambda e: e.page.close(dialog)

    def send(e):
        e.page.close(dialog)
        on_send(reasons.value)

    send_button.on_click = send
    return dialog


def add_report_action(page: ft.Page, row: ft.Row, question: str, answer: str, article_url: str):
    """Put a small "Report" link under an AI reply. Google Play requires a way to flag AI output."""
    column = row.controls[0]
    link = ft.TextButton(
        t("Report"),
        icon=ft.Icons.FLAG_OUTLINED,
        style=ft.ButtonStyle(color=ft.Colors.GREY_500, padding=ft.padding.symmetric(horizontal=6)),
        tooltip=t("Report this answer as wrong, harmful or offensive"),
    )

    def send(reason: str):
        sent = report_reply(get_api_url(), question, answer, article_url, reason)
        link.text = t("Reported. Thank you.") if sent else t("Could not send report. Try again.")
        link.icon = ft.Icons.FLAG if sent else ft.Icons.FLAG_OUTLINED
        link.disabled = sent
        page.update()

    def start_sending(reason: str):
        link.disabled = True
        page.update()
        page.run_thread(send, reason)

    link.on_click = lambda _: page.open(report_dialog(start_sending))
    column.controls.append(link)


def typing_indicator():
    return ft.Container(
        content=ft.Row(
            [
                ft.ProgressRing(width=16, height=16, stroke_width=2, color=ft.Colors.BLUE_400),
                ft.Text(t("BitPulse is thinking…"), size=13, italic=True, color=ft.Colors.BLUE_300),
            ],
            spacing=12,
        ),
        padding=ft.padding.all(12),
        bgcolor="#0F172A",
        border_radius=20,
        width=200,
    )


def chat_panel(
    page: ft.Page,
    article_url: str = "",
    hint: str = "Ask BitPulse something…",
    chat_height: int | None = None,
    greeting: str = "",
    header: ft.Control | None = None,
):
    """Build a chat column. With *article_url* the backend answers about that article.

    *header* becomes the first, scrollable item of the message list.
    """
    chat_list = ft.ListView(
        expand=chat_height is None,
        height=chat_height,
        spacing=15,
        auto_scroll=True,
        padding=10,
    )
    if header is not None:
        chat_list.controls.append(header)
    if greeting:
        chat_list.controls.append(create_chat_bubble(t(greeting), is_user=False)[0])
    conversation_history: list[dict] = []
    sending = {"value": False}

    def set_busy(busy: bool):
        sending["value"] = busy
        chat_input.disabled = busy
        send_button.content.disabled = busy

    async def send_message_click(e):
        user_text = (chat_input.value or "").strip()
        if not user_text or sending["value"]:
            return

        api_url = get_api_url()
        if not api_url:
            chat_list.controls.append(create_chat_bubble(t(NO_BACKEND_MESSAGE), is_user=False)[0])
            page.update()
            return

        set_busy(True)
        chat_list.controls.append(create_chat_bubble(user_text, is_user=True)[0])
        chat_input.value = ""
        page.update()

        indicator = typing_indicator()
        chat_list.controls.append(indicator)
        page.update()

        reply_row, reply_label = create_chat_bubble("", is_user=False)
        streamed: list[str] = []

        def on_chunk(piece: str):
            """Called from the worker thread for every piece of the reply."""
            if not streamed:
                if indicator in chat_list.controls:
                    chat_list.controls.remove(indicator)
                chat_list.controls.append(reply_row)
            streamed.append(piece)
            reply_label.value = "".join(streamed)
            page.update()

        try:
            reply, error_message = await asyncio.to_thread(
                stream_chat_message,
                api_url,
                user_text,
                conversation_history,
                market_service.live_price_ref,
                news_service.all_news_cache[:12],
                market_service.market_summary_ref,
                on_chunk,
                article_url,
            )
            if indicator in chat_list.controls:
                chat_list.controls.remove(indicator)
            if error_message:
                if reply_row in chat_list.controls:
                    chat_list.controls.remove(reply_row)
                chat_list.controls.append(create_chat_bubble(t(error_message), is_user=False)[0])
            else:
                reply_label.value = reply
                if reply_row not in chat_list.controls:
                    chat_list.controls.append(reply_row)
                add_report_action(page, reply_row, user_text, reply, article_url)
                conversation_history.extend(
                    [{"role": "user", "text": user_text}, {"role": "assistant", "text": reply}]
                )
                del conversation_history[:-MAX_STORED_TURNS]
        except Exception:
            logger.exception("Chat request failed")
            if indicator in chat_list.controls:
                chat_list.controls.remove(indicator)
            if reply_row in chat_list.controls:
                chat_list.controls.remove(reply_row)
            chat_list.controls.append(create_chat_bubble(t(ERR_UNREACHABLE), is_user=False)[0])
        finally:
            set_busy(False)
            page.update()

    chat_input = ft.TextField(
        hint_text=t(hint),
        hint_style=ft.TextStyle(color=ft.Colors.GREY_600),
        expand=True,
        on_submit=send_message_click,
        border_radius=25,
        bgcolor="#0F172A",
        border_color="#1E293B",
        focused_border_color=ft.Colors.BLUE_500,
        content_padding=ft.padding.symmetric(horizontal=20, vertical=15),
        max_length=600,
    )

    send_button = ft.Container(
        content=ft.IconButton(
            icon=ft.Icons.SEND_ROUNDED,
            on_click=send_message_click,
            icon_color=ft.Colors.WHITE,
            icon_size=20,
            tooltip=t("Send message"),
        ),
        bgcolor=ft.Colors.BLUE_600,
        shape=ft.BoxShape.CIRCLE,
        margin=ft.padding.only(left=8),
    )

    return ft.Column(
        expand=chat_height is None,
        controls=[
            chat_list,
            ft.Container(padding=10, content=ft.Row([chat_input, send_button])),
        ],
    )
