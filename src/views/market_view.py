import logging
import math
import threading
from datetime import datetime

import flet as ft

import services.market_service as market_service
from services import i18n
from services.ai_service import get_api_url
from services.i18n import t

logger = logging.getLogger("bitpulse.market_view")


def price_axis(lo: float, hi: float) -> tuple[int, int, int]:
    """Pick (min_y, max_y, step) for the price axis so [lo, hi] always fits inside it.

    The step is a whole-dollar 1/2/5 x 10^n value (labels only draw where they land exactly
    on a tick, so fractional steps would hide them), and both bounds sit on the tick grid.
    """
    if hi < lo:
        lo, hi = hi, lo
    span = hi - lo
    pad = span * 0.04 if span > 0 else max(abs(hi) * 0.01, 1)
    lo, hi = lo - pad, hi + pad

    raw = (hi - lo) / 5
    magnitude = 10 ** max(0, math.floor(math.log10(raw))) if raw >= 1 else 1
    step = next(m * magnitude for m in (1, 2, 5, 10) if m * magnitude >= raw)

    min_y = math.floor(lo / step) * step
    max_y = math.ceil(hi / step) * step
    return min_y, max_y, step


def format_axis_price(value: float, step: int) -> str:
    if step >= 1000:
        return f"{value / 1000:.0f}k"
    if step >= 100:
        return f"{value / 1000:.1f}k"
    return f"{value:,.0f}"


def chart_height(page: ft.Page) -> int:
    """Chart height: the room left under the cards and the price, at least 200 dp.

    The market screen scrolls, and a scrolling column has no "rest of the screen" to fill, so the
    chart gets a height. Before it scrolled, the largest system font, a small phone or a phone
    turned sideways pushed the chart and the period buttons off the bottom, out of reach.
    """
    # ~470 dp is what the header, the tabs, the two cards, the price lines and the period
    # buttons take at the normal font size; bigger fonts push the page into scrolling.
    height = page.height or 800
    return int(min(600, max(200, height - 470)))


def market_view_component(page: ft.Page):
    state_lock = threading.Lock()
    state = {"loading": False, "pending": None}
    view_container = ft.Column(expand=True)

    fng_value = ft.Text(
        "--",
        size=24,
        weight="bold",
        animate_opacity=ft.Animation(400, ft.AnimationCurve.EASE_OUT),
    )
    fng_label = ft.Text(t("Loading..."), size=12, color=ft.Colors.GREY_500, max_lines=2)
    fng_ring = ft.ProgressRing(
        width=28, height=28, stroke_width=4, value=0.0, bgcolor="#1E293B"
    )

    current_price_label = ft.Text(
        "$ --",
        size=32,
        weight="bold",
        animate_opacity=ft.Animation(500, ft.AnimationCurve.EASE_OUT),
    )

    change_label = ft.Text(
        "",
        size=13,
        weight="bold",
        animate_opacity=ft.Animation(500, ft.AnimationCurve.EASE_OUT),
    )

    current_time_label = ft.Text(
        t("Waiting for data..."), size=12, color=ft.Colors.GREY_500
    )
    high_label = ft.Text(t("High: {price}", price="--"), size=12, color=ft.Colors.GREEN_400, weight="bold")
    low_label = ft.Text(t("Low: {price}", price="--"), size=12, color=ft.Colors.RED_400, weight="bold")

    selected_period = {"value": "1D"}

    retry_container = ft.Container(
        content=ft.OutlinedButton(
            t("Retry"),
            icon=ft.Icons.REFRESH_ROUNDED,
            on_click=lambda _: request_period(selected_period["value"]),
        ),
        alignment=ft.alignment.center,
        visible=False,
    )

    chart_data_series = ft.LineChartData(
        data_points=[],
        color=ft.Colors.ORANGE_ACCENT,
        stroke_width=2,
        curved=True,
        # Without this the smoothed curve bulges past the real high/low on sharp moves.
        prevent_curve_over_shooting=True,
        below_line_bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.ORANGE_ACCENT),
    )

    persistent_chart = ft.LineChart(
        data_series=[chart_data_series],
        animate=ft.Animation(800, ft.AnimationCurve.EASE_IN_OUT_CUBIC),
        expand=True,
        interactive=True,
        left_axis=ft.ChartAxis(show_labels=False),
        bottom_axis=ft.ChartAxis(show_labels=False),
        tooltip_bgcolor=ft.Colors.with_opacity(0.9, ft.Colors.BLACK),
    )

    chart_container = ft.Container(
        height=chart_height(page),
        bgcolor="#0F172A",
        border_radius=20,
        padding=15,
        alignment=ft.alignment.center,
        shadow=ft.BoxShadow(
            spread_radius=1,
            blur_radius=20,
            color=ft.Colors.with_opacity(0.3, ft.Colors.BLACK),
        ),
        content=ft.ProgressRing(width=36, height=36, color=ft.Colors.ORANGE_ACCENT),
    )

    period_buttons = {}

    def make_period_button(label):
        btn = ft.Container(
            content=ft.Text(t(label), size=13, weight="bold", color=ft.Colors.GREY_500),
            padding=ft.padding.symmetric(horizontal=14, vertical=6),
            border_radius=20,
            bgcolor="transparent",
            animate=ft.Animation(200, ft.AnimationCurve.EASE_OUT),
            on_click=lambda _, p=label: request_period(p),
            ink=True,
        )
        period_buttons[label] = btn
        return btn

    def set_active_period(period):
        for p, btn in period_buttons.items():
            if p == period:
                btn.bgcolor = ft.Colors.ORANGE_ACCENT
                btn.content.color = ft.Colors.WHITE
            else:
                btn.bgcolor = "transparent"
                btn.content.color = ft.Colors.GREY_500
            if btn.page:
                btn.update()

    def _apply_market_data(data: dict, is_first_load: bool):
        """Apply fetched market data to all UI elements."""
        prices = data.get("prices", [])
        if not prices:
            return

        last_price = data.get("current_price") or prices[-1]
        change_pct = data.get("change_pct", 0.0)
        high = data.get("high") or max(prices)
        low = data.get("low") or min(prices)

        market_service.live_price_ref = f"${last_price:,.2f}"

        # Animate price
        current_price_label.opacity = 0
        change_label.opacity = 0
        if current_price_label.page:
            current_price_label.update()
            change_label.update()

        current_price_label.value = market_service.live_price_ref
        change_label.value = (
            f"{'▲' if change_pct >= 0 else '▼'} {abs(change_pct):.2f}%"
        )
        change_label.color = (
            ft.Colors.GREEN_400 if change_pct >= 0 else ft.Colors.RED_400
        )
        high_label.value = t("High: {price}", price=f"${high:,.2f}")
        low_label.value = t("Low: {price}", price=f"${low:,.2f}")
        current_time_label.value = t("Live • {time}", time=datetime.now().strftime("%H:%M:%S"))
        current_time_label.color = ft.Colors.GREY_500

        # Build chart points with normalized X axis (0 to 100) for smooth morphing
        n = len(prices)
        if n > 1:
            points = [
                ft.LineChartDataPoint((i / (n - 1)) * 100, p, tooltip=f"${p:,.2f}") for i, p in enumerate(prices)
            ]
        else:
            points = [ft.LineChartDataPoint(0, prices[0])] if prices else []

        # Scale to the plotted prices: the headline high/low can come from a different window
        # than the series, and anything outside [min_y, max_y] is drawn off the chart.
        min_y, max_y, y_step = price_axis(min(prices), max(prices))
        persistent_chart.min_y = min_y
        persistent_chart.max_y = max_y
        persistent_chart.min_x = 0
        persistent_chart.max_x = 100
        # A label is only drawn where it lands exactly on a tick, so labels sit on the tick grid
        # and the axis interval matches the grid step.
        persistent_chart.right_axis = ft.ChartAxis(
            labels_size=44,
            labels_interval=y_step,
            labels=[
                ft.ChartAxisLabel(
                    value=v,
                    label=ft.Text(
                        format_axis_price(v, y_step),
                        size=10,
                        color=ft.Colors.GREY_500,
                        no_wrap=True,
                    ),
                )
                for v in range(min_y + y_step, max_y, y_step)
            ],
        )

        timestamps = data.get("timestamps", [])
        if timestamps and len(timestamps) >= 2:

            def fmt_ts(ts):
                dt = datetime.fromtimestamp(ts)
                if selected_period["value"] in ["1H", "1D"]:
                    return dt.strftime("%H:%M")
                elif selected_period["value"] in ["1W", "1M"]:
                    return i18n.short_date(dt)
                else:
                    return i18n.short_date(dt, with_year=True)

            x_step = 25
            labels = []
            for x_val in range(0, 101, x_step):
                idx = round(x_val / 100 * (len(timestamps) - 1))
                labels.append(
                    ft.ChartAxisLabel(
                        value=x_val,
                        label=ft.Text(fmt_ts(timestamps[idx]), size=10, color=ft.Colors.GREY_500),
                    )
                )

            persistent_chart.bottom_axis = ft.ChartAxis(
                labels_size=22, labels_interval=x_step, labels=labels
            )
            persistent_chart.left_axis = ft.ChartAxis(labels_size=0, show_labels=False)

        persistent_chart.horizontal_grid_lines = ft.ChartGridLines(
            interval=y_step,
            color=ft.Colors.with_opacity(0.1, ft.Colors.WHITE),
            width=1,
        )

        chart_color = ft.Colors.GREEN_400 if change_pct >= 0 else ft.Colors.RED_400
        chart_data_series.color = chart_color
        chart_data_series.below_line_bgcolor = ft.Colors.with_opacity(0.1, chart_color)

        if is_first_load:
            chart_data_series.data_points = points
            chart_container.content = persistent_chart
            if chart_container.page:
                chart_container.update()
        else:
            chart_data_series.data_points = points
            if persistent_chart.page:
                persistent_chart.update()

        current_price_label.opacity = 1
        change_label.opacity = 1
        if current_price_label.page:
            current_price_label.update()
            change_label.update()

        # Fear & Greed
        fng = data.get("fng")
        if fng:
            try:
                val = int(fng["value"])
                fng_value.value = str(val)
                fng_label.value = t(fng["value_classification"])
                fng_color = (
                    ft.Colors.GREEN_ACCENT
                    if val > 50
                    else (ft.Colors.ORANGE_ACCENT if val > 30 else ft.Colors.RED_ACCENT)
                )
                fng_value.color = fng_color
                fng_ring.color = fng_color
                fng_ring.value = val / 100.0
            except (KeyError, TypeError, ValueError):
                fng_label.value = t("Unavailable")
        else:
            fng_label.value = t("Unavailable")

        halving_value.value = format_halving(data.get("block_height"))
        retry_container.visible = False

    def request_period(period):
        with state_lock:
            if state["loading"]:
                state["pending"] = period
                return
            state["loading"] = True
        threading.Thread(target=_load_loop, args=(period,), daemon=True).start()

    def _load_loop(period):
        while True:
            try:
                update_data(period)
            except Exception:
                logger.exception("Market update failed")
            with state_lock:
                period, state["pending"] = state["pending"], None
                if period is None:
                    state["loading"] = False
                    return

    def update_data(period):
        selected_period["value"] = period

        is_first_load = chart_container.content != persistent_chart
        # Show the chart saved on the phone right away; the backend can take a few seconds to
        # wake up, and an empty spinner on every launch feels broken.
        saved = market_service.load_cached_market(period)
        showed_saved = False
        if saved and saved.get("prices"):
            try:
                _apply_market_data(saved, is_first_load)
                is_first_load = False
                showed_saved = True
                current_time_label.value = t("Saved data · updating…")
                current_time_label.color = ft.Colors.GREY_600
                page.update()
            except Exception:
                logger.exception("Saved chart render failed")

        if is_first_load:
            chart_container.content = ft.Container(
                alignment=ft.alignment.center,
                content=ft.ProgressRing(
                    width=36, height=36, color=ft.Colors.ORANGE_ACCENT
                ),
            )
            if chart_container.page:
                chart_container.update()
        elif not showed_saved:
            current_time_label.value = t("Updating...")
            current_time_label.color = ft.Colors.GREY_600
            if current_time_label.page:
                current_time_label.update()

        set_active_period(period)

        data = market_service.fetch_price_from_api(get_api_url(), period)

        if data and data.get("prices"):
            try:
                _apply_market_data(data, is_first_load)
                market_service.save_market_cache(period, data)
            except Exception:
                logger.exception("Chart render failed")
                current_time_label.value = t("Could not display chart data")
                current_time_label.color = ft.Colors.RED_ACCENT
        else:
            cached = market_service.load_cached_market(period)
            if cached and cached.get("prices"):
                try:
                    _apply_market_data(cached, is_first_load)
                    current_time_label.value = t("Showing cached data · connection lost")
                    current_time_label.color = ft.Colors.ORANGE_ACCENT
                except Exception:
                    logger.exception("Cached chart render failed")
            else:
                current_time_label.value = t("Connection lost · tap Retry")
                current_time_label.color = ft.Colors.RED_ACCENT
                retry_container.visible = True
                if is_first_load:
                    # Nothing to draw: replace the spinner, which would otherwise turn forever.
                    chart_container.content = ft.Column(
                        [
                            ft.Icon(ft.Icons.CLOUD_OFF_ROUNDED, color=ft.Colors.GREY_600, size=36),
                            ft.Text(t("No internet connection"), color=ft.Colors.GREY_500),
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=8,
                    )

        page.update()

    def update_market_ui():
        chart_container.height = chart_height(page)
        request_period(selected_period["value"])

    def format_halving(block_height):
        days = market_service.estimate_days_to_halving(block_height)
        return t("~{days} Days", days=days) if days > 0 else t("Imminent")

    halving_value = ft.Text(format_halving(None), size=16, weight="bold", color=ft.Colors.WHITE)

    fng_card = ft.Container(
        expand=True,
        padding=15,
        bgcolor="#0F172A",
        border_radius=15,
        animate_opacity=ft.Animation(600, ft.AnimationCurve.EASE_OUT),
        shadow=ft.BoxShadow(
            spread_radius=1,
            blur_radius=15,
            color=ft.Colors.with_opacity(0.2, ft.Colors.BLACK),
        ),
        # The label sits under the number with the card's full width: beside it, "Extreme"
        # broke into "Extre" / "me" on a 5-inch phone. It may still wrap between words.
        content=ft.Column(
            [
                ft.Text(t("Sentiment"), size=10, color=ft.Colors.GREY_500, weight="bold"),
                ft.Row(
                    [fng_ring, fng_value],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                fng_label,
            ],
            spacing=2,
        ),
    )

    halving_card = ft.Container(
        expand=True,
        padding=15,
        bgcolor="#0F172A",
        border_radius=15,
        animate_opacity=ft.Animation(600, ft.AnimationCurve.EASE_OUT),
        shadow=ft.BoxShadow(
            spread_radius=1,
            blur_radius=15,
            color=ft.Colors.with_opacity(0.2, ft.Colors.BLACK),
        ),
        content=ft.Column(
            [
                ft.Text(t("Next Halving"), size=10, color=ft.Colors.GREY_500, weight="bold"),
                ft.Row(
                    [
                        ft.Icon(ft.Icons.AUTO_AWESOME, color=ft.Colors.BLUE_400, size=22),
                        ft.Container(content=halving_value, expand=True),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Text(t("Estimated"), size=9, color=ft.Colors.GREY_600, italic=True),
            ],
            spacing=2,
        ),
    )

    main_view = ft.Column(
        expand=True,
        scroll=ft.ScrollMode.AUTO,
        controls=[
            # Widgets Row (F&G + Halving)
            ft.Container(
                padding=ft.padding.only(left=20, right=20, top=20, bottom=10),
                content=ft.Row(spacing=15, controls=[fng_card, halving_card]),
            ),
            # Chart and Price Card
            ft.Container(
                padding=ft.padding.only(left=10, right=10, bottom=16),
                content=ft.Column(
                    [
                        ft.Text("BTC / USD", size=13, color=ft.Colors.GREY_500),
                        ft.Row(
                            [current_price_label, change_label],
                            spacing=10,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            wrap=True,
                        ),
                        current_time_label,
                        ft.Row([high_label, low_label], spacing=15, wrap=True),
                        chart_container,
                        ft.Row(
                            [
                                make_period_button("1H"),
                                make_period_button("1D"),
                                make_period_button("1W"),
                                make_period_button("1M"),
                                make_period_button("1Y"),
                                make_period_button("5Y"),
                            ],
                            alignment=ft.MainAxisAlignment.CENTER,
                            scroll=ft.ScrollMode.AUTO,
                        ),
                        retry_container,
                    ],
                    spacing=8,
                ),
            ),
        ],
    )

    view_container.controls.append(main_view)

    previous_resize = page.on_resized

    def on_resized(e):
        # Turning the phone or unfolding it changes the height the chart should take.
        chart_container.height = chart_height(page)
        if chart_container.page:
            chart_container.update()
        if previous_resize:
            previous_resize(e)

    page.on_resized = on_resized
    return view_container, update_market_ui
