import flet as ft

from services.i18n import t
from views.chat_panel import chat_panel

GREETING = (
    "I'm BitPulse, a Bitcoin market assistant. I follow the live price, market sentiment "
    "and today's crypto headlines, and I can explain what's going on."
)


PRIVACY_POLICY_URL = "https://echomeran.github.io/bitpulse/privacy.html"

# Shown above the chat. The answers are AI-generated and educational, so say so plainly.
DISCLAIMER = (
    "For education only, not financial advice. Answers are AI-generated and can be wrong; "
    "check important facts and do your own research before any decision."
)


def ai_view_component(page: ft.Page, on_contact_click=None):
    # The title and disclaimer are the first item of the chat list, so they scroll away as the
    # conversation grows. Kept above the list, they took half the screen with the largest system
    # font and left one line of chat once the keyboard was open.
    header = ft.Column(
        [
            ft.Text(t("BitPulse AI Assistant"), size=24, weight="bold"),
            ft.Text(t(DISCLAIMER), size=11, color=ft.Colors.GREY_500),
            ft.Row(
                [
                    ft.TextButton(
                        t("Privacy policy"),
                        on_click=lambda _: page.launch_url(PRIVACY_POLICY_URL),
                        style=ft.ButtonStyle(
                            color=ft.Colors.BLUE_300, padding=ft.padding.all(0)
                        ),
                    ),
                    ft.TextButton(
                        t("Contact us"),
                        on_click=on_contact_click,
                        visible=on_contact_click is not None,
                        style=ft.ButtonStyle(
                            color=ft.Colors.BLUE_300, padding=ft.padding.all(0)
                        ),
                    ),
                ],
                spacing=16,
                wrap=True,
            ),
            ft.Divider(height=1, color="#333333"),
        ],
        spacing=2,
    )
    return ft.Column(
        [chat_panel(page, greeting=GREETING, header=header)],
        expand=True,
    )
