import flet as ft

from services.i18n import t

# Google Play's News policy asks news apps for a clearly labelled in-app contact page.
CONTACT_EMAIL = "bitpulseapp.support@gmail.com"
WEBSITE_URL = "https://echomeran.github.io/bitpulse/"
PRIVACY_POLICY_URL = "https://echomeran.github.io/bitpulse/privacy.html"
DELETE_DATA_URL = "https://echomeran.github.io/bitpulse/delete-data.html"


def _link(page: ft.Page, label: str, url: str, icon) -> ft.TextButton:
    return ft.TextButton(
        label,
        icon=icon,
        on_click=lambda _: page.launch_url(url),
        style=ft.ButtonStyle(color=ft.Colors.BLUE_300),
    )


def contact_view_component(page: ft.Page, on_back_click) -> ft.Column:
    back_bar = ft.Container(
        bgcolor="#121212",
        padding=ft.padding.symmetric(horizontal=4, vertical=4),
        content=ft.Row(
            [
                ft.IconButton(
                    icon=ft.Icons.ARROW_BACK_IOS_NEW_ROUNDED,
                    icon_color=ft.Colors.WHITE,
                    on_click=on_back_click,
                    icon_size=20,
                    tooltip=t("Back"),
                ),
                ft.Text(t("Contact us"), size=13, color=ft.Colors.GREY_400),
            ],
            spacing=0,
        ),
    )

    body = ft.Container(
        padding=20,
        content=ft.Column(
            [
                ft.Text(t("Contact us"), size=24, weight="bold"),
                ft.Text(t("BitPulse is made by EchomeraN, an independent developer.")),
                ft.Text(
                    t(
                        "Questions, corrections, a problem with a news story or a request to "
                        "delete your data: write to us and we will reply by email."
                    ),
                    color=ft.Colors.GREY_400,
                ),
                ft.Container(height=4),
                ft.FilledButton(
                    t("Email us"),
                    icon=ft.Icons.MAIL_OUTLINE_ROUNDED,
                    on_click=lambda _: page.launch_url(
                        f"mailto:{CONTACT_EMAIL}?subject=BitPulse"
                    ),
                ),
                # One line that scrolls sideways: with the largest system font the address
                # would otherwise break in the middle ("...@gm" / "ail.com").
                ft.Row(
                    [ft.Text(CONTACT_EMAIL, selectable=True, no_wrap=True, color=ft.Colors.BLUE_200)],
                    scroll=ft.ScrollMode.AUTO,
                ),
                ft.Divider(height=30, color="#222222"),
                ft.Text(t("About the news"), size=16, weight="bold"),
                ft.Text(
                    t(
                        "BitPulse does not write the news. Every story names the publisher it "
                        "comes from and links to the original article."
                    ),
                    color=ft.Colors.GREY_400,
                ),
                ft.Divider(height=30, color="#222222"),
                _link(page, t("Website"), WEBSITE_URL, ft.Icons.PUBLIC_ROUNDED),
                _link(page, t("Privacy policy"), PRIVACY_POLICY_URL, ft.Icons.SHIELD_OUTLINED),
                _link(page, t("Delete your data"), DELETE_DATA_URL, ft.Icons.DELETE_OUTLINE_ROUNDED),
            ],
            spacing=8,
        ),
    )

    return ft.Column(
        expand=True,
        spacing=0,
        controls=[
            back_bar,
            ft.Container(height=1, bgcolor="#222222"),
            ft.Column([body], expand=True, scroll=ft.ScrollMode.AUTO),
        ],
    )
