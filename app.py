from __future__ import annotations

import os
import re
import uuid
from copy import deepcopy
from html import escape
from io import StringIO
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import psycopg
import streamlit as st
from psycopg.types.json import Json


st.set_page_config(
    page_title="Cost Ladder & Stacked Bar Builder",
    page_icon="assets/stack-studio-icon.png",
    layout="wide",
    initial_sidebar_state="collapsed",
)

PALETTE = [
    "#0064E6",
    "#2A9D8F",
    "#FFCA34",
    "#E76F51",
    "#635BFF",
    "#3A86C8",
    "#84A59D",
    "#F28482",
]

DEFAULT_DATA = {
    "bars": [
        {
            "id": "bar_capex",
            "label": "CAPEX programme",
            "segments": [
                {"id": "seg_capex_cost", "label": "CAPEX", "value": 18.8, "color": "#FFCA34"},
            ],
        },
        {
            "id": "bar_scheme_1",
            "label": "Scheme 1 net investment",
            "segments": [
                {"id": "seg_1_em", "label": "E&M", "value": 50.0, "color": "#2A9D8F"},
                {"id": "seg_1_builder", "label": "Builder", "value": 50.0, "color": "#0064E6"},
            ],
        },
        {
            "id": "bar_scheme_2",
            "label": "Scheme 2 net investment",
            "segments": [
                {"id": "seg_2_em", "label": "E&M", "value": 20.0, "color": "#2A9D8F"},
                {"id": "seg_2_builder", "label": "Builder", "value": 30.0, "color": "#0064E6"},
            ],
        },
    ]
}

DEFAULT_SETTINGS = {
    "chart_title": "Renovation cost ladder",
    "chart_subtitle": "Incremental net investment by scheme",
    "chart_mode": "Cost ladder",
    "x_axis_title": "",
    "y_axis_title": "Cost",
    "unit_prefix": "$",
    "unit_suffix": "M",
    "decimal_places": 1,
    "orientation": "Vertical",
    "bar_gap": 0.32,
    "bar_label_font_size": 12,
    "axis_title_font_size": 13,
    "show_values": True,
    "show_totals": True,
    "show_legend": True,
    "show_grid": True,
    "show_connectors": True,
    "show_cumulative_axis": True,
}

LEGACY_DEFAULT_TEXT = {
    "chart_title": {"Development cost ladder"},
    "chart_subtitle": {"CAPEX programme and incremental net investment by scheme"},
}


def upgrade_legacy_default_text(settings: dict) -> dict:
    """Replace only the original example text; preserve custom titles and subtitles."""
    upgraded = deepcopy(settings)
    for key, legacy_values in LEGACY_DEFAULT_TEXT.items():
        if upgraded.get(key) in legacy_values:
            upgraded[key] = DEFAULT_SETTINGS[key]
    return upgraded


def uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def bar_label_key(bar_id: str) -> str:
    return f"bar_label_{bar_id}"


def segment_label_key(segment_id: str) -> str:
    return f"segment_label_{segment_id}"


def segment_value_key(segment_id: str) -> str:
    return f"segment_value_{segment_id}"


def segment_color_key(segment_id: str) -> str:
    return f"segment_color_{segment_id}"


def segment_description_key(segment_id: str) -> str:
    return f"segment_description_{segment_id}"


def ensure_state() -> None:
    if "chart_data" not in st.session_state:
        st.session_state.chart_data = deepcopy(DEFAULT_DATA)
    if "chart_settings" not in st.session_state:
        st.session_state.chart_settings = {
            key: st.session_state.get(key, value)
            for key, value in DEFAULT_SETTINGS.items()
        }
    for key, value in DEFAULT_SETTINGS.items():
        if key not in st.session_state:
            st.session_state[key] = st.session_state.chart_settings.get(key, value)
    st.session_state.chart_settings = upgrade_legacy_default_text(
        st.session_state.chart_settings
    )
    for key, legacy_values in LEGACY_DEFAULT_TEXT.items():
        if st.session_state.get(key) in legacy_values:
            st.session_state[key] = DEFAULT_SETTINGS[key]
    if "active_chart_id" not in st.session_state:
        st.session_state.active_chart_id = None
    if "save_chart_name" not in st.session_state:
        st.session_state.save_chart_name = st.session_state.chart_title
    if "show_chart_setup" not in st.session_state:
        st.session_state.show_chart_setup = True


def sync_settings_from_widgets() -> None:
    """Copy Chart setup widgets into the serialisable settings model."""
    st.session_state.chart_settings = {
        key: st.session_state.get(key, value)
        for key, value in DEFAULT_SETTINGS.items()
    }


def sync_data_from_widgets() -> None:
    """Copy widget values into the serialisable chart model."""
    for bar in st.session_state.chart_data["bars"]:
        bar["label"] = st.session_state.get(bar_label_key(bar["id"]), bar["label"])
        for segment in bar["segments"]:
            segment["label"] = st.session_state.get(
                segment_label_key(segment["id"]), segment["label"]
            )
            segment["value"] = float(
                st.session_state.get(segment_value_key(segment["id"]), segment["value"])
            )
            segment["color"] = st.session_state.get(
                segment_color_key(segment["id"]), segment["color"]
            )
            segment["description"] = st.session_state.get(
                segment_description_key(segment["id"]), segment.get("description", "")
            )


def clear_data_widget_keys() -> None:
    prefixes = (
        "bar_label_",
        "segment_label_",
        "segment_value_",
        "segment_color_",
        "segment_description_",
    )
    for key in list(st.session_state.keys()):
        if key.startswith(prefixes):
            del st.session_state[key]


def clear_bar_widget_keys(bar: dict) -> None:
    st.session_state.pop(bar_label_key(bar["id"]), None)
    for segment in bar["segments"]:
        st.session_state.pop(segment_label_key(segment["id"]), None)
        st.session_state.pop(segment_value_key(segment["id"]), None)
        st.session_state.pop(segment_color_key(segment["id"]), None)
        st.session_state.pop(segment_description_key(segment["id"]), None)


def add_bar() -> None:
    sync_data_from_widgets()
    count = len(st.session_state.chart_data["bars"])
    st.session_state.chart_data["bars"].append(
        {
            "id": uid("bar"),
            "label": f"New bar {count + 1}",
            "segments": [
                {
                    "id": uid("segment"),
                    "label": "Segment 1",
                    "value": 10.0,
                    "color": PALETTE[count % len(PALETTE)],
                    "description": "",
                }
            ],
        }
    )


def delete_bar(bar_id: str) -> None:
    sync_data_from_widgets()
    bars = st.session_state.chart_data["bars"]
    if len(bars) <= 1:
        return
    target = next((bar for bar in bars if bar["id"] == bar_id), None)
    if target:
        clear_bar_widget_keys(target)
        st.session_state.chart_data["bars"] = [bar for bar in bars if bar["id"] != bar_id]


def add_segment(bar_id: str) -> None:
    sync_data_from_widgets()
    bar = next(bar for bar in st.session_state.chart_data["bars"] if bar["id"] == bar_id)
    count = len(bar["segments"])
    bar["segments"].append(
        {
            "id": uid("segment"),
            "label": f"Segment {count + 1}",
            "value": 10.0,
            "color": PALETTE[(count + 2) % len(PALETTE)],
            "description": "",
        }
    )


def delete_segment(bar_id: str, segment_id: str) -> None:
    sync_data_from_widgets()
    bar = next(bar for bar in st.session_state.chart_data["bars"] if bar["id"] == bar_id)
    if len(bar["segments"]) <= 1:
        return
    target = next((seg for seg in bar["segments"] if seg["id"] == segment_id), None)
    if target:
        st.session_state.pop(segment_label_key(segment_id), None)
        st.session_state.pop(segment_value_key(segment_id), None)
        st.session_state.pop(segment_color_key(segment_id), None)
        st.session_state.pop(segment_description_key(segment_id), None)
        bar["segments"] = [seg for seg in bar["segments"] if seg["id"] != segment_id]


def limit_description_lines(segment_id: str) -> None:
    """Keep the optional legend description to three user-editable lines."""
    key = segment_description_key(segment_id)
    value = st.session_state.get(key, "")
    st.session_state[key] = "\n".join(value.splitlines()[:3])


def move_segment(bar_id: str, segment_id: str, direction: str) -> None:
    """Move a segment up or down in the chart's visual stacking order."""
    sync_data_from_widgets()
    bar = next(bar for bar in st.session_state.chart_data["bars"] if bar["id"] == bar_id)
    segments = bar["segments"]
    current_index = next(
        index for index, segment in enumerate(segments) if segment["id"] == segment_id
    )
    # Data is stored bottom-to-top; the editor displays it top-to-bottom.
    target_index = current_index + 1 if direction == "up" else current_index - 1
    if 0 <= target_index < len(segments):
        segments[current_index], segments[target_index] = (
            segments[target_index],
            segments[current_index],
        )


def reset_example() -> None:
    clear_data_widget_keys()
    st.session_state.chart_data = deepcopy(DEFAULT_DATA)
    st.session_state.chart_settings = deepcopy(DEFAULT_SETTINGS)
    for key, value in DEFAULT_SETTINGS.items():
        st.session_state[key] = value
    st.session_state.active_chart_id = None
    st.session_state.save_chart_name = DEFAULT_SETTINGS["chart_title"]


def get_settings() -> dict:
    sync_settings_from_widgets()
    return deepcopy(st.session_state.chart_settings)


def get_database_url() -> str:
    """Read Neon credentials without triggering alerts when no secrets file exists."""
    environment_url = str(os.environ.get("DATABASE_URL") or "").strip()
    if environment_url:
        return environment_url

    secrets_files = (
        Path.home() / ".streamlit" / "secrets.toml",
        Path(__file__).parent / ".streamlit" / "secrets.toml",
    )
    if not any(path.exists() for path in secrets_files):
        return ""
    try:
        secret_url = st.secrets.get("DATABASE_URL")
    except Exception:
        secret_url = None
    return str(secret_url or "").strip()


@st.cache_resource(show_spinner=False)
def initialise_database(connection_url: str) -> bool:
    """Create the shared chart-library table on first use."""
    with psycopg.connect(connection_url, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS stack_studio_saved_charts (
                    id BIGSERIAL PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    chart_data JSONB NOT NULL,
                    chart_settings JSONB NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
    return True


def save_chart_record(connection_url: str, name: str, data: dict, settings: dict) -> int:
    """Insert a chart or replace the saved chart with the same name."""
    with psycopg.connect(connection_url, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO stack_studio_saved_charts (name, chart_data, chart_settings)
                VALUES (%s, %s, %s)
                ON CONFLICT (name) DO UPDATE SET
                    chart_data = EXCLUDED.chart_data,
                    chart_settings = EXCLUDED.chart_settings,
                    updated_at = NOW()
                RETURNING id
                """,
                (name, Json(data), Json(settings)),
            )
            return int(cursor.fetchone()[0])


def list_chart_records(connection_url: str) -> list[dict]:
    with psycopg.connect(connection_url, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, name, updated_at
                FROM stack_studio_saved_charts
                ORDER BY updated_at DESC, name ASC
                """
            )
            return [
                {"id": int(row[0]), "name": row[1], "updated_at": row[2]}
                for row in cursor.fetchall()
            ]


def load_chart_record(connection_url: str, chart_id: int) -> dict | None:
    with psycopg.connect(connection_url, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, name, chart_data, chart_settings
                FROM stack_studio_saved_charts
                WHERE id = %s
                """,
                (chart_id,),
            )
            row = cursor.fetchone()
    if row is None:
        return None
    return {
        "id": int(row[0]),
        "name": row[1],
        "chart_data": row[2],
        "chart_settings": row[3],
    }


def delete_chart_record(connection_url: str, chart_id: int) -> str | None:
    with psycopg.connect(connection_url, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM stack_studio_saved_charts
                WHERE id = %s
                RETURNING name
                """,
                (chart_id,),
            )
            row = cursor.fetchone()
    return row[0] if row else None


def database_failure(action: str, error: Exception) -> None:
    """Keep database diagnostics server-side and show a safe message in the UI."""
    print(f"Neon {action} failed: {type(error).__name__}")
    st.session_state.library_feedback = (
        "error",
        f"Could not {action} the chart in Neon. Check DATABASE_URL and the database status, then try again.",
    )


def save_current_chart() -> None:
    sync_data_from_widgets()
    name = st.session_state.get("save_chart_name", "").strip()
    if not name:
        st.session_state.library_feedback = ("error", "Enter a chart name before saving.")
        return
    try:
        chart_id = save_chart_record(
            get_database_url(),
            name,
            deepcopy(st.session_state.chart_data),
            get_settings(),
        )
        st.session_state.active_chart_id = chart_id
        st.session_state.library_feedback = (
            "success",
            f"Saved “{name}”. Saving with the same name will update this library entry.",
        )
    except Exception as error:
        database_failure("save", error)


def load_selected_chart() -> None:
    chart_id = st.session_state.get("saved_chart_selector")
    if chart_id is None:
        return
    try:
        record = load_chart_record(get_database_url(), int(chart_id))
        if record is None:
            st.session_state.library_feedback = (
                "error",
                "That saved chart no longer exists. Choose another library entry.",
            )
            return
        clear_data_widget_keys()
        st.session_state.chart_data = deepcopy(record["chart_data"])
        st.session_state.chart_settings = upgrade_legacy_default_text(
            {
                key: record["chart_settings"].get(key, default)
                for key, default in DEFAULT_SETTINGS.items()
            }
        )
        for key in DEFAULT_SETTINGS:
            st.session_state[key] = st.session_state.chart_settings[key]
        st.session_state.active_chart_id = record["id"]
        st.session_state.save_chart_name = record["name"]
        st.session_state.library_feedback = ("success", f"Loaded “{record['name']}”.")
    except Exception as error:
        database_failure("load", error)


def reset_delete_confirmation() -> None:
    st.session_state.confirm_chart_delete = False


def delete_selected_chart() -> None:
    chart_id = st.session_state.get("saved_chart_selector")
    if chart_id is None:
        return
    try:
        name = delete_chart_record(get_database_url(), int(chart_id))
        if st.session_state.get("active_chart_id") == chart_id:
            st.session_state.active_chart_id = None
        st.session_state.pop("saved_chart_selector", None)
        st.session_state.confirm_chart_delete = False
        st.session_state.library_feedback = (
            "success",
            f"Deleted “{name}” from the library." if name else "The saved chart was already removed.",
        )
    except Exception as error:
        database_failure("delete", error)


def format_value(value: float, settings: dict) -> str:
    decimals = int(settings["decimal_places"])
    return f'{settings["unit_prefix"]}{value:,.{decimals}f}{settings["unit_suffix"]}'


def contrasting_text(hex_color: str) -> str:
    value = hex_color.lstrip("#")
    if len(value) != 6:
        return "#172033"
    red, green, blue = (int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))
    channels = []
    for channel in (red, green, blue):
        channels.append(channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4)
    luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    return "#172033" if luminance > 0.42 else "#FFFFFF"


def prepare_grouped_legends(data: dict, settings: dict) -> tuple[list[dict], int]:
    """Build per-bar colour keys with segment values and optional descriptions."""
    groups = []
    tallest_group = 0
    line_height = 17
    item_gap = 8

    for bar in data["bars"]:
        items = []
        group_height = 0
        longest_line = 0
        for segment in reversed(bar["segments"]):
            label = segment["label"].strip() or "Untitled segment"
            value_label = format_value(float(segment["value"]), settings)
            legend_label = f"{label}, {value_label}"
            description_lines = [
                line.strip()
                for line in segment.get("description", "").splitlines()[:3]
                if line.strip()
            ]
            longest_line = max(
                longest_line,
                len(legend_label),
                *(len(line) for line in description_lines),
            )
            legend_text = escape(legend_label)
            if description_lines:
                description_text = "<br>".join(escape(line) for line in description_lines)
                legend_text += (
                    '<br><span style="font-size:10px;color:#667085">'
                    f"{description_text}</span>"
                )
            items.append(
                {
                    "text": legend_text,
                    "color": segment["color"],
                    "y_offset": group_height,
                    "line_count": 1 + len(description_lines),
                }
            )
            group_height += (1 + len(description_lines)) * line_height + item_gap

        group_height = max(0, group_height - item_gap)
        groups.append(
            {
                "bar_name": bar["label"].strip() or "Untitled bar",
                "items": items,
                "width": min(220, max(72, longest_line * 6.6 + 30)),
            }
        )
        tallest_group = max(tallest_group, group_height)

    return groups, tallest_group


def add_grouped_legends(figure: go.Figure, groups: list[dict], start_offset: int) -> None:
    """Place each segment key directly beneath its own bar."""
    for group in groups:
        swatch_offset = -group["width"] / 2
        for item in group["items"]:
            yshift = -(start_offset + item["y_offset"])
            figure.add_annotation(
                x=group["bar_name"],
                y=0,
                xref="x",
                yref="paper",
                text="■",
                showarrow=False,
                xanchor="left",
                yanchor="top",
                xshift=swatch_offset,
                yshift=yshift,
                font=dict(size=12, color=item["color"]),
                name="Grouped legend swatch",
            )
            figure.add_annotation(
                x=group["bar_name"],
                y=0,
                xref="x",
                yref="paper",
                text=item["text"],
                showarrow=False,
                xanchor="left",
                yanchor="top",
                xshift=swatch_offset + 19,
                yshift=yshift,
                align="left",
                font=dict(size=11, color="#344054"),
                name="Grouped legend label",
            )


def place_shallow_segment_labels(
    figure: go.Figure,
    candidates: list[dict],
    settings: dict,
    height: int,
    value_range: float,
) -> None:
    """Move labels that do not fit inside vertical bars to their right-hand side."""
    if not settings["show_values"] or value_range <= 0:
        return

    margin = figure.layout.margin
    plot_height = max(1, height - int(margin.t) - int(margin.b))
    minimum_inside_height = 30
    minimum_label_gap = 17
    labels_by_bar: dict[int, list[dict]] = {}

    for candidate in candidates:
        if not candidate["label"] or candidate["value"] <= 0:
            continue
        pixel_height = candidate["value"] / value_range * plot_height
        if pixel_height >= minimum_inside_height:
            continue
        figure.data[candidate["trace_index"]].text = [""]
        figure.data[candidate["trace_index"]].textposition = "none"
        candidate["pixel_center"] = (
            candidate["start"] + candidate["value"] / 2
        ) / value_range * plot_height
        labels_by_bar.setdefault(candidate["bar_index"], []).append(candidate)

    for bar_index, labels in labels_by_bar.items():
        labels.sort(key=lambda item: item["pixel_center"])
        adjusted_positions = []
        for label in labels:
            previous = adjusted_positions[-1] if adjusted_positions else None
            position = label["pixel_center"]
            if previous is not None:
                position = max(position, previous + minimum_label_gap)
            adjusted_positions.append(position)

        if adjusted_positions:
            overflow = max(0, adjusted_positions[-1] - (plot_height - 6))
            adjusted_positions = [position - overflow for position in adjusted_positions]
            underflow = max(0, 6 - adjusted_positions[0])
            adjusted_positions = [position + underflow for position in adjusted_positions]

        for label, adjusted_position in zip(labels, adjusted_positions):
            segment_center_y = label["start"] + label["value"] / 2
            adjusted_label_y = adjusted_position * value_range / plot_height
            pointer_start_x = bar_index + (1 - float(settings["bar_gap"])) / 2
            pointer_elbow_x = pointer_start_x + 0.025
            pointer_end_x = pointer_start_x + 0.04
            figure.add_shape(
                type="path",
                xref="x",
                yref="y",
                path=(
                    f"M {pointer_start_x},{segment_center_y} "
                    f"L {pointer_elbow_x},{segment_center_y} "
                    f"L {pointer_end_x},{adjusted_label_y}"
                ),
                line=dict(color="#98A2B3", width=1),
                layer="above",
            )
            figure.add_annotation(
                x=pointer_start_x + 0.05,
                y=segment_center_y,
                xref="x",
                yref="y",
                text=escape(label["label"]),
                showarrow=False,
                xanchor="left",
                yanchor="middle",
                yshift=adjusted_position - label["pixel_center"],
                font=dict(size=11, color="#172033"),
                name="Shallow segment value",
            )

    if labels_by_bar:
        figure.layout.margin.r = max(int(margin.r), 72)


def calculate_bar_positions(data: dict, ladder: bool) -> tuple[list[float], list[float], list[float]]:
    """Return bar bases, own subtotals, and stack tops for the selected chart logic.

    In cost-ladder mode, the first bar is the shared CAPEX base. Every later
    scheme starts from that same base instead of accumulating the prior scheme.
    """
    bar_starts = []
    bar_totals = []
    stack_tops = []
    shared_base = 0.0

    for bar_index, bar in enumerate(data["bars"]):
        bar_total = sum(max(0.0, float(segment["value"])) for segment in bar["segments"])
        if not ladder or bar_index == 0:
            bar_start = 0.0
        else:
            bar_start = shared_base
        if ladder and bar_index == 0:
            shared_base = bar_total

        bar_starts.append(bar_start)
        bar_totals.append(bar_total)
        stack_tops.append(bar_start + bar_total)

    return bar_starts, bar_totals, stack_tops


def add_total_cost_axis_labels(
    figure: go.Figure,
    totals: list[float],
    settings: dict,
) -> None:
    """Label each scheme's independent total cost beside the vertical value axis."""
    if not settings.get("show_cumulative_axis", True):
        return
    for total in totals[1:]:
        figure.add_annotation(
            x=0,
            xref="paper",
            y=total,
            yref="y",
            text=f"Total cost = <b>HK${total:,.{int(settings['decimal_places'])}f}M</b>",
            showarrow=False,
            xanchor="left",
            yanchor="bottom",
            xshift=10,
            yshift=4,
            align="left",
            font=dict(size=12, color="#475467"),
            name="Total cost",
        )


def build_figure(data: dict, settings: dict, height: int = 560, transparent: bool = False) -> go.Figure:
    figure = go.Figure()
    vertical = settings["orientation"] == "Vertical"
    ladder = settings.get("chart_mode", "Stacked bars") == "Cost ladder"
    grouped_legend = bool(settings["show_legend"] and vertical)
    legend_groups, tallest_legend_group = (
        prepare_grouped_legends(data, settings) if grouped_legend else ([], 0)
    )
    legend_start = 50 + (24 if settings["x_axis_title"].strip() else 0)
    seen_labels: set[str] = set()
    bar_starts, bar_totals, totals = calculate_bar_positions(data, ladder)
    label_candidates = []
    connector_half_width = (1 - float(settings["bar_gap"])) / 2
    colours_by_label: dict[str, set[str]] = {}
    for bar in data["bars"]:
        for segment in bar["segments"]:
            label = segment["label"].strip() or "Untitled segment"
            colours_by_label.setdefault(label, set()).add(segment["color"])

    for bar_index, bar in enumerate(data["bars"]):
        bar_name = bar["label"].strip() or "Untitled bar"
        bar_start = bar_starts[bar_index]
        segment_running_total = bar_start

        if ladder and bar_index > 0 and settings.get("show_connectors", True):
            connector_style = dict(color="#94A3B8", width=1.5, dash="dot")
            if vertical:
                figure.add_shape(
                    type="line",
                    x0=connector_half_width,
                    x1=bar_index - connector_half_width,
                    y0=bar_start,
                    y1=bar_start,
                    line=connector_style,
                    layer="below",
                )
            else:
                figure.add_shape(
                    type="line",
                    x0=bar_start,
                    x1=bar_start,
                    y0=connector_half_width,
                    y1=bar_index - connector_half_width,
                    line=connector_style,
                    layer="below",
                )

        for segment in bar["segments"]:
            segment_name = segment["label"].strip() or "Untitled segment"
            value = max(0.0, float(segment["value"]))
            segment_stack_start = segment_running_total
            segment_start = segment_stack_start if ladder else 0.0
            segment_running_total += value
            value_label = format_value(value, settings) if settings["show_values"] and value else ""
            hover_value = format_value(value, settings)
            hover_template = (
                f"<b>{escape(bar_name)}</b><br>{escape(segment_name)}: {escape(hover_value)}"
            )
            if ladder:
                hover_template += f"<br>Total cost: {escape(format_value(segment_running_total, settings))}"
            hover_template += "<extra></extra>"
            legend_name = f"{segment_name}, {hover_value}"
            if len(colours_by_label[segment_name]) > 1:
                legend_name = f"{segment_name} · {bar_name}, {hover_value}"
            common = dict(
                name=legend_name,
                legendgroup=legend_name,
                showlegend=bool(
                    settings["show_legend"]
                    and not grouped_legend
                    and legend_name not in seen_labels
                ),
                marker_color=segment["color"],
                text=[value_label],
                textposition="inside",
                insidetextanchor="middle",
                textfont=dict(size=12, color=contrasting_text(segment["color"])),
                hovertemplate=hover_template,
                cliponaxis=False,
            )
            if ladder:
                common["base"] = segment_start
            if vertical:
                trace = go.Bar(x=[bar_name], y=[value], **common)
            else:
                trace = go.Bar(y=[bar_name], x=[value], orientation="h", **common)
            figure.add_trace(trace)
            if vertical:
                label_candidates.append(
                    {
                        "trace_index": len(figure.data) - 1,
                        "bar_index": bar_index,
                        "start": segment_stack_start,
                        "value": value,
                        "label": value_label,
                    }
                )
            seen_labels.add(legend_name)

    title_text = f"<b>{escape(settings['chart_title'].strip() or 'Untitled chart')}</b>"
    subtitle = settings["chart_subtitle"].strip()
    if subtitle:
        title_text += (
            '<br><span style="font-size:13px;font-weight:400;color:#667085">'
            f"{escape(subtitle)}</span>"
        )

    if settings["show_totals"]:
        for bar, bar_total, stack_top in zip(data["bars"], bar_totals, totals):
            bar_name = bar["label"].strip() or "Untitled bar"
            subtotal_label = f"<b>{escape(format_value(bar_total, settings))}</b>"
            if vertical:
                figure.add_annotation(
                    x=bar_name,
                    y=stack_top,
                    text=subtotal_label,
                    showarrow=False,
                    yshift=18,
                    font=dict(size=13, color="#172033"),
                    name="Bar subtotal",
                )
            else:
                figure.add_annotation(
                    x=stack_top,
                    y=bar_name,
                    text=subtotal_label,
                    showarrow=False,
                    xshift=14,
                    xanchor="left",
                    font=dict(size=13, color="#172033"),
                    name="Bar subtotal",
                )

    if vertical and ladder:
        add_total_cost_axis_labels(figure, totals, settings)

    axis_common = dict(
        showline=True,
        linecolor="#CBD5E1",
        linewidth=1,
        ticks="outside",
        tickcolor="#CBD5E1",
        zeroline=False,
        fixedrange=True,
    )
    background = "rgba(0,0,0,0)" if transparent else "#FFFFFF"
    if grouped_legend:
        bottom_margin = legend_start + tallest_legend_group + 28
    else:
        bottom_margin = 122 if settings["show_legend"] else 76
    figure.update_layout(
        barmode="overlay" if ladder else "stack",
        showlegend=bool(settings["show_legend"] and not grouped_legend),
        bargap=float(settings["bar_gap"]),
        height=height,
        title=dict(text=title_text, x=0.035, y=0.94, xanchor="left", yanchor="top"),
        title_font=dict(family="Inter, Segoe UI, Arial, sans-serif", size=24, color="#172033"),
        font=dict(family="Inter, Segoe UI, Arial, sans-serif", color="#172033"),
        paper_bgcolor=background,
        plot_bgcolor=background,
        margin=dict(l=76, r=44, t=126 if subtitle else 98, b=bottom_margin),
        hoverlabel=dict(bgcolor="#172033", font_color="#FFFFFF", font_size=13),
        uniformtext=dict(mode="hide", minsize=10),
        legend=dict(
            orientation="h",
            x=0,
            y=-0.19,
            xanchor="left",
            yanchor="top",
            font=dict(size=12, color="#344054"),
            bgcolor="rgba(0,0,0,0)",
        ),
    )
    figure.update_xaxes(
        **axis_common,
        title=dict(
            text=settings["x_axis_title"],
            font=dict(size=int(settings["axis_title_font_size"]), color="#475467"),
        ),
        tickfont=dict(
            size=int(settings["bar_label_font_size"]) if vertical else 12,
            color="#475467",
        ),
        showgrid=bool(settings["show_grid"] and not vertical),
        gridcolor="#E8EDF3",
        automargin=True,
    )
    figure.update_yaxes(
        **axis_common,
        title=dict(
            text=settings["y_axis_title"],
            font=dict(size=int(settings["axis_title_font_size"]), color="#475467"),
        ),
        tickfont=dict(
            size=12 if vertical else int(settings["bar_label_font_size"]),
            color="#475467",
        ),
        showgrid=bool(settings["show_grid"] and vertical),
        gridcolor="#E8EDF3",
        automargin=True,
    )

    largest_total = max(totals, default=0.0)
    if vertical:
        figure.update_yaxes(range=[0, largest_total * 1.22 if largest_total else 1])
        figure.update_xaxes(showgrid=False)
    else:
        figure.update_xaxes(range=[0, largest_total * 1.28 if largest_total else 1])
        figure.update_yaxes(showgrid=False, autorange="reversed")

    if grouped_legend:
        add_grouped_legends(figure, legend_groups, legend_start)
    if vertical:
        place_shallow_segment_labels(
            figure,
            label_candidates,
            settings,
            height,
            largest_total * 1.22 if largest_total else 1,
        )
    return figure


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip()).strip("-.")
    return cleaned or "stacked-bar-chart"


def chart_as_csv(data: dict, settings: dict) -> bytes:
    rows = []
    ladder = settings.get("chart_mode", "Stacked bars") == "Cost ladder"
    bar_starts, _, stack_tops = calculate_bar_positions(data, ladder)
    for bar_index, bar in enumerate(data["bars"], start=1):
        data_index = bar_index - 1
        bar_start = bar_starts[data_index]
        total_cost = stack_tops[data_index]
        for segment_index, segment in enumerate(bar["segments"], start=1):
            rows.append(
                {
                    "Bar order": bar_index,
                    "Bar": bar["label"],
                    "Segment order": segment_index,
                    "Segment": segment["label"],
                    "Legend description": segment.get("description", ""),
                    "Value": segment["value"],
                    "Colour": segment["color"],
                    "Bar start": bar_start,
                    "Total cost": total_cost,
                }
            )
    buffer = StringIO()
    pd.DataFrame(rows).to_csv(buffer, index=False)
    return buffer.getvalue().encode("utf-8")


CUSTOM_CSS = """
<style>
:root {
    --blue-600: #0064E6;
    --blue-700: #0053BC;
    --ink-900: #172033;
    --ink-600: #475467;
    --ink-500: #667085;
    --surface: #FFFFFF;
    --canvas: #F4F7FB;
    --line: #DEE5EE;
    --accent: var(--blue-600);
    --text: var(--ink-900);
    --panel: var(--surface);
}
html, body, [class*="css"], .stApp {
    font-family: Inter, "Segoe UI", Arial, sans-serif;
    color: var(--text);
}
.stApp { background: var(--canvas); }
#MainMenu, footer { visibility: hidden; }
header[data-testid="stHeader"] { display: none; }
.block-container {
    max-width: 1800px;
    padding-top: 1.35rem;
    padding-bottom: 3rem;
    padding-left: 2rem;
    padding-right: 2rem;
}
.app-header {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 0 0 20px 0;
    border-bottom: 1px solid var(--line);
    margin-bottom: 22px;
}
.brand-mark {
    width: 40px;
    height: 40px;
    border-radius: 8px;
    background: var(--accent);
    display: flex;
    align-items: flex-end;
    justify-content: center;
    gap: 3px;
    padding: 9px;
    box-sizing: border-box;
}
.brand-mark span { display: block; width: 5px; background: white; border-radius: 1px; }
.brand-mark span:nth-child(1) { height: 13px; }
.brand-mark span:nth-child(2) { height: 22px; }
.brand-mark span:nth-child(3) { height: 17px; }
.brand-name { font-size: 18px; line-height: 1.2; font-weight: 750; letter-spacing: -0.02em; }
.brand-subtitle {
    margin-top: 4px;
    color: var(--ink-500);
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 10px;
    letter-spacing: 0.13em;
    text-transform: uppercase;
}
.live-badge {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 8px;
    color: var(--ink-600);
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
}
.live-dot { width: 7px; height: 7px; border-radius: 50%; background: #2A9D8F; }
.section-title {
    font-size: 15px;
    font-weight: 700;
    letter-spacing: -0.01em;
    margin: 0 0 4px 0;
}
.section-kicker {
    color: var(--ink-500);
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    margin-bottom: 8px;
}
.preview-heading {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    margin-bottom: 12px;
}
.preview-note { color: var(--ink-500); font-size: 12px; }
.workspace-panel {
    background: var(--panel);
    border-top: 1px solid var(--line);
    padding-top: 16px;
}
.stMarkdown, .stText, label, p { line-height: 1.55; }
div[data-testid="stPlotlyChart"] {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
    overflow: hidden;
}
div[data-testid="stMetric"] {
    border-top: 1px solid var(--line);
    padding-top: 10px;
}
div[data-testid="stMetricLabel"] { color: var(--ink-500); font-size: 12px; }
div[data-testid="stMetricValue"] { font-size: 21px; font-weight: 700; }
div[data-testid="stVerticalBlockBorderWrapper"] {
    background: var(--surface);
    border-color: var(--line) !important;
    border-radius: 9px !important;
}
.stTextInput input, .stNumberInput input, .stTextArea textarea, div[data-baseweb="select"] > div {
    min-height: 42px;
    border-color: #CBD5E1 !important;
    border-radius: 6px !important;
    background-color: #FFFFFF;
}
.stTextInput input:focus, .stNumberInput input:focus, .stTextArea textarea:focus {
    border-color: var(--accent) !important;
    box-shadow: 0 0 0 2px rgba(0, 100, 230, 0.14) !important;
}
.stButton button, .stDownloadButton button {
    min-height: 42px;
    border-radius: 6px;
    border: 1px solid #CBD5E1;
    background: #FFFFFF;
    color: var(--ink-900);
    font-weight: 650;
    transition: background-color 160ms ease-out, border-color 160ms ease-out, transform 160ms ease-out;
}
.stButton button:hover, .stDownloadButton button:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: #F5F9FF;
}
.stButton button:active, .stDownloadButton button:active { transform: scale(0.98); }
.stButton button:focus-visible, .stDownloadButton button:focus-visible {
    outline: 3px solid rgba(0, 100, 230, 0.28);
    outline-offset: 2px;
}
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"] {
    background: var(--accent);
    color: #FFFFFF;
    border-color: var(--accent);
}
.stButton button[kind="primary"]:hover, .stDownloadButton button[kind="primary"]:hover {
    background: var(--blue-700);
    color: #FFFFFF;
}
.stButton button:disabled { color: #98A2B3; background: #F2F4F7; border-color: #E4E7EC; }
.segment-row-label {
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 10px;
    color: var(--ink-500);
    letter-spacing: 0.08em;
    text-transform: uppercase;
    margin: 8px 0 4px;
}
.export-note { color: var(--ink-600); font-size: 13px; line-height: 1.6; }
.small-divider { border-top: 1px solid var(--line); margin: 16px 0; }
[data-testid="stColorPicker"] { min-height: 42px; }
[data-testid="stColorPicker"] > div { min-height: 42px; }
@media (max-width: 768px) {
    .block-container { padding: 1rem 1rem 2rem; }
    .live-badge { display: none; }
    .brand-subtitle { font-size: 9px; }
    .stButton button, .stDownloadButton button, .stTextInput input, .stNumberInput input { min-height: 44px; }
}
@media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { transition-duration: 0.01ms !important; }
}
</style>
"""


ensure_state()
sync_settings_from_widgets()
sync_data_from_widgets()
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
st.toggle("Show chart setup", key="show_chart_setup")

if st.session_state.show_chart_setup:
    settings_column, preview_column, export_column = st.columns([0.92, 2.35, 0.94], gap="large")
else:
    preview_column, export_column = st.columns([3.27, 0.94], gap="large")

if st.session_state.show_chart_setup:
    with settings_column:
        st.markdown('<div class="section-kicker">Chart setup</div>', unsafe_allow_html=True)
        st.markdown('<div class="section-title">Words, units & layout</div>', unsafe_allow_html=True)
        st.text_input("Chart title", key="chart_title", placeholder="Renovation cost ladder")
        st.text_input("Subtitle", key="chart_subtitle", placeholder="Optional context")
        st.radio("Chart type", ["Cost ladder", "Stacked bars"], key="chart_mode", horizontal=True)
        if st.session_state.chart_mode == "Cost ladder":
            st.caption("The first bar is the shared CAPEX base; each scheme starts from that same base.")
        st.text_input("Horizontal axis title", key="x_axis_title", placeholder="Optional")
        st.text_input("Value axis title", key="y_axis_title", placeholder="Cost")
        prefix_column, suffix_column = st.columns(2)
        prefix_column.text_input("Prefix", key="unit_prefix", help="For example: $ or HK$")
        suffix_column.text_input("Suffix", key="unit_suffix", help="For example: M, % or units")
        st.select_slider("Decimal places", options=[0, 1, 2, 3], key="decimal_places")
        st.radio("Bar direction", ["Vertical", "Horizontal"], key="orientation", horizontal=True)
        st.slider("Space between bars", min_value=0.05, max_value=0.65, step=0.01, key="bar_gap")
        st.slider(
            "Bar label font size",
            min_value=8,
            max_value=24,
            step=1,
            key="bar_label_font_size",
            help="Adjust bar names without changing value-axis numbers, totals, or segment values.",
        )
        st.slider(
            "Axis title font size",
            min_value=8,
            max_value=24,
            step=1,
            key="axis_title_font_size",
            help="Adjust the horizontal and value-axis titles independently of the bar labels.",
        )
        st.markdown('<div class="small-divider"></div>', unsafe_allow_html=True)
        st.toggle("Segment values", key="show_values")
        st.toggle("Show totals", key="show_totals")
        st.toggle("Legend", key="show_legend")
        if st.session_state.orientation == "Vertical":
            st.caption("Each bar has its own colour-key group underneath it.")
        st.toggle("Gridlines", key="show_grid")
        st.toggle(
            "Ladder connectors",
            key="show_connectors",
            disabled=st.session_state.chart_mode != "Cost ladder",
        )
        if st.session_state.chart_mode == "Cost ladder" and st.session_state.orientation == "Vertical":
            st.toggle(
                "Total cost on Y-axis",
                key="show_cumulative_axis",
                help="Shows each scheme's independent total cost in HK$M beside the Y-axis.",
            )
        st.markdown('<div class="small-divider"></div>', unsafe_allow_html=True)
        st.button("Reset to the example", use_container_width=True, on_click=reset_example)
        st.caption("Reset replaces the current chart with the three-step cost-ladder example.")

settings = get_settings()
current_data = deepcopy(st.session_state.chart_data)
preview_height = int(st.session_state.get("export_height", 900))
preview_figure = build_figure(
    current_data,
    settings,
    height=preview_height,
    transparent=bool(st.session_state.get("transparent_export", False)),
)
browser_export_config = {
    "displayModeBar": True,
    "displaylogo": False,
    "responsive": True,
    "modeBarButtonsToRemove": [
        "zoom2d",
        "pan2d",
        "select2d",
        "lasso2d",
        "zoomIn2d",
        "zoomOut2d",
        "autoScale2d",
        "resetScale2d",
        "hoverClosestCartesian",
        "hoverCompareCartesian",
        "toggleSpikelines",
    ],
    "toImageButtonOptions": {
        "format": str(st.session_state.get("export_format", "PNG")).lower(),
        "filename": safe_filename(
            str(st.session_state.get("export_filename", settings["chart_title"].lower()))
        ),
        "width": int(st.session_state.get("export_width", 1400)),
        "height": preview_height,
        "scale": int(st.session_state.get("export_scale", 2)),
    },
}
all_segments = [segment for bar in current_data["bars"] for segment in bar["segments"]]
grand_total = sum(float(segment["value"]) for segment in all_segments)
is_ladder = settings["chart_mode"] == "Cost ladder"
_, _, current_stack_tops = calculate_bar_positions(current_data, is_ladder)
summary_total = max(current_stack_tops, default=0.0) if is_ladder else grand_total

with preview_column:
    st.markdown(
        """
        <div class="preview-heading">
            <div><div class="section-kicker">Canvas</div><div class="section-title">Live preview</div></div>
            <div class="preview-note">Use the camera icon to download · updates automatically</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.plotly_chart(
        preview_figure,
        use_container_width=True,
        config=browser_export_config,
        key="live_chart",
    )
    metric_columns = st.columns(3)
    metric_columns[0].metric("Bars", len(current_data["bars"]))
    metric_columns[1].metric("Segments", len(all_segments))
    metric_columns[2].metric(
        "Highest total cost" if is_ladder else "Combined value",
        format_value(summary_total, settings),
    )

    st.markdown('<div class="small-divider"></div>', unsafe_allow_html=True)
    editor_heading, add_bar_column = st.columns([2.4, 1])
    with editor_heading:
        st.markdown('<div class="section-kicker">Data editor</div>', unsafe_allow_html=True)
        st.markdown('<div class="section-title">Bars & segments</div>', unsafe_allow_html=True)
    add_bar_column.button("+ Add bar", type="primary", use_container_width=True, on_click=add_bar)
    st.caption(
        "Rows follow the chart from top to bottom. Use the arrow buttons to change the stacking "
        "order; the legend updates with them. Values must be zero or greater."
    )

    _, _, editor_stack_tops = calculate_bar_positions(st.session_state.chart_data, is_ladder)
    for bar_index, bar in enumerate(st.session_state.chart_data["bars"], start=1):
        with st.container(border=True):
            number_column, label_column, delete_column = st.columns([0.48, 2.5, 0.9])
            number_column.markdown(
                f'<div class="segment-row-label">Bar {bar_index:02d}</div>', unsafe_allow_html=True
            )
            label_column.text_input(
                "Bar label",
                value=bar["label"],
                key=bar_label_key(bar["id"]),
                label_visibility="collapsed",
                placeholder="Bar label",
            )
            delete_column.button(
                "Delete bar",
                key=f"delete_{bar['id']}",
                use_container_width=True,
                disabled=len(st.session_state.chart_data["bars"]) == 1,
                on_click=delete_bar,
                args=(bar["id"],),
            )
            st.markdown(
                '<div class="segment-row-label">Colour &nbsp; / &nbsp; Segment name &nbsp; / &nbsp; Value &nbsp; / &nbsp; Reorder</div>',
                unsafe_allow_html=True,
            )
            segment_count = len(bar["segments"])
            for visual_index, segment in enumerate(reversed(bar["segments"])):
                colour_column, name_column, value_column, up_column, down_column, remove_column = st.columns(
                    [0.62, 1.58, 0.95, 0.34, 0.34, 0.68]
                )
                colour_column.color_picker(
                    "Segment colour",
                    value=segment["color"],
                    key=segment_color_key(segment["id"]),
                    label_visibility="collapsed",
                )
                name_column.text_input(
                    "Segment name",
                    value=segment["label"],
                    key=segment_label_key(segment["id"]),
                    label_visibility="collapsed",
                    placeholder="Segment name",
                )
                step = 1.0 if int(settings["decimal_places"]) == 0 else 10 ** (-int(settings["decimal_places"]))
                value_column.number_input(
                    "Segment value",
                    min_value=0.0,
                    value=float(segment["value"]),
                    step=float(step),
                    format=f"%.{int(settings['decimal_places'])}f",
                    key=segment_value_key(segment["id"]),
                    label_visibility="collapsed",
                )
                up_column.button(
                    "↑",
                    key=f"move_up_{segment['id']}",
                    help="Move this segment up in the chart",
                    use_container_width=True,
                    disabled=visual_index == 0,
                    on_click=move_segment,
                    args=(bar["id"], segment["id"], "up"),
                )
                down_column.button(
                    "↓",
                    key=f"move_down_{segment['id']}",
                    help="Move this segment down in the chart",
                    use_container_width=True,
                    disabled=visual_index == segment_count - 1,
                    on_click=move_segment,
                    args=(bar["id"], segment["id"], "down"),
                )
                remove_column.button(
                    "Remove",
                    key=f"remove_{segment['id']}",
                    use_container_width=True,
                    disabled=segment_count == 1,
                    on_click=delete_segment,
                    args=(bar["id"], segment["id"]),
                )
                st.text_area(
                    "Legend description",
                    value=segment.get("description", ""),
                    key=segment_description_key(segment["id"]),
                    placeholder="Optional legend description — up to three lines",
                    help="Appears beneath the segment name in the legend. Press Enter for additional lines.",
                    height=92,
                    max_chars=240,
                    label_visibility="collapsed",
                    on_change=limit_description_lines,
                    args=(segment["id"],),
                )
            bar_total = sum(float(segment["value"]) for segment in bar["segments"])
            segment_action, total_column = st.columns([1.15, 2.8])
            segment_action.button(
                "+ Add segment",
                key=f"add_segment_{bar['id']}",
                use_container_width=True,
                on_click=add_segment,
                args=(bar["id"],),
            )
            if is_ladder:
                if bar_index == 1:
                    total_text = (
                        "Shared CAPEX: <strong style='color:#172033'>"
                        f"{escape(format_value(bar_total, settings))}</strong>"
                    )
                else:
                    total_text = (
                        f"Net investment: <strong style='color:#172033'>{escape(format_value(bar_total, settings))}</strong>"
                        f" &nbsp;·&nbsp; Total cost: <strong style='color:#172033'>"
                        f"{escape(format_value(editor_stack_tops[bar_index - 1], settings))}</strong>"
                    )
            else:
                total_text = f"Bar total: <strong style='color:#172033'>{escape(format_value(bar_total, settings))}</strong>"
            total_column.markdown(
                f"<p style='text-align:right;color:#667085;font-size:12px;margin-top:10px;'>{total_text}</p>",
                unsafe_allow_html=True,
            )

with export_column:
    st.markdown('<div class="section-kicker">Chart library</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Save & reopen</div>', unsafe_allow_html=True)

    feedback = st.session_state.pop("library_feedback", None)
    if feedback:
        feedback_type, feedback_message = feedback
        if feedback_type == "success":
            st.success(feedback_message)
        else:
            st.error(feedback_message)

    connection_url = get_database_url()
    saved_charts = []
    database_online = False
    if not connection_url:
        st.info("Connect Neon to save charts and reopen them after deployment.")
        with st.expander("Connect Neon"):
            st.markdown(
                "1. Create a Neon project and copy its connection string.\n"
                "2. For local use, add it to `.streamlit/secrets.toml`.\n"
                "3. On Railway, add the same value as the `DATABASE_URL` service variable."
            )
            st.code('DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=require"')
    else:
        try:
            initialise_database(connection_url)
            saved_charts = list_chart_records(connection_url)
            database_online = True
        except Exception as error:
            print(f"Neon connection failed: {type(error).__name__}")
            st.error(
                "Neon is configured but could not be reached. Check DATABASE_URL and "
                "whether the Neon compute is available. Chart editing and exports still work."
            )

    if database_online:
        st.text_input(
            "Chart name",
            key="save_chart_name",
            max_chars=120,
            help="Saving with an existing name replaces that saved version.",
        )
        st.button(
            "Save chart",
            type="primary",
            use_container_width=True,
            on_click=save_current_chart,
        )
        st.caption("Stores the current bars, colours, titles, units and layout settings.")

        if saved_charts:
            records_by_id = {record["id"]: record for record in saved_charts}
            st.selectbox(
                "Saved charts",
                options=list(records_by_id),
                format_func=lambda chart_id: records_by_id[chart_id]["name"],
                key="saved_chart_selector",
                on_change=reset_delete_confirmation,
            )
            selected_record = records_by_id[st.session_state.saved_chart_selector]
            st.caption(
                f"{len(saved_charts)} saved chart{'s' if len(saved_charts) != 1 else ''} · "
                f"Updated {selected_record['updated_at']:%d %b %Y, %H:%M}"
            )
            load_column, delete_column = st.columns(2)
            load_column.button(
                "Load",
                use_container_width=True,
                on_click=load_selected_chart,
            )
            delete_column.button(
                "Delete",
                use_container_width=True,
                disabled=not st.session_state.get("confirm_chart_delete", False),
                on_click=delete_selected_chart,
            )
            st.checkbox("Confirm permanent deletion", key="confirm_chart_delete")
        else:
            st.caption("No saved charts yet. Your first save will appear here.")

    st.markdown('<div class="small-divider"></div>', unsafe_allow_html=True)
    st.markdown('<div class="section-kicker">Snapshot</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Export your chart</div>', unsafe_allow_html=True)
    st.markdown(
        '<p class="export-note">The download uses the same titles, values and colours shown in the live preview.</p>',
        unsafe_allow_html=True,
    )
    default_filename = safe_filename(settings["chart_title"].lower())
    st.text_input("File name", value=default_filename, key="export_filename")
    st.selectbox("Image format", ["PNG", "SVG"], key="export_format")
    st.number_input("Width (px)", min_value=600, max_value=4000, value=1400, step=100, key="export_width")
    st.number_input("Height (px)", min_value=400, max_value=3000, value=900, step=50, key="export_height")
    st.select_slider(
        "PNG resolution",
        options=[1, 2, 3],
        value=2,
        format_func=lambda value: f"{value}×",
        key="export_scale",
        help="2× is recommended for presentations. SVG is vector and ignores this setting.",
    )
    st.toggle("Transparent background", key="transparent_export")

    st.info("Use the camera icon at the top-right of the live preview to download your image.")
    st.caption(
        "The image is generated in your browser, so no server-side Chromium is required. "
        "PNG suits slides and documents; SVG supports lossless resizing and further editing."
    )

    st.markdown('<div class="small-divider"></div>', unsafe_allow_html=True)
    st.download_button(
        "Download chart data (CSV)",
        data=chart_as_csv(current_data, settings),
        file_name=f"{safe_filename(st.session_state.export_filename)}-data.csv",
        mime="text/csv",
        use_container_width=True,
    )
    st.caption("CSV contains values, colours, each bar's starting level and its running total.")
