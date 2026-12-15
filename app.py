import math
import re
from html import escape
from typing import Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Gaelic Football Match Analysis App", layout="wide")

st.markdown("""
<style>
/* Tighten sidebar vertical spacing */
section[data-testid="stSidebar"] .block-container {
    padding-top: 0.5rem !important;
}

section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
    gap: 0.35rem !important;
}
 
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3 {
    margin-top: 0.25rem !important;
    margin-bottom: 0.15rem !important;
}

section[data-testid="stSidebar"] hr {
    margin-top: 0.35rem !important;
    margin-bottom: 0.35rem !important;
}

section[data-testid="stSidebar"] label {
    margin-bottom: 0.1rem !important;
}
/* Tighten overall page spacing */
.block-container {
    padding-top: 0.6rem !important;
    padding-bottom: 0.5rem !important;
}

/* Reduce spacing between elements globally */
div[data-testid="stVerticalBlock"] {
    gap: 0.35rem !important;
}

/* Tighten headings */
h1, h2, h3, h4 {
    margin-top: 0.15rem !important;
    margin-bottom: 0.45rem !important;
    padding-bottom: 0rem !important;
}

/* Reduce markdown paragraph spacing */
p {
    margin-top: 0rem !important;
    margin-bottom: 0.15rem !important;
}

/* Reduce divider spacing */
hr {
    margin-top: 0.3rem !important;
    margin-bottom: 0.3rem !important;
}

/* Reduce tab spacing */
button[data-baseweb="tab"] {
    padding-top: 0.2rem !important;
    padding-bottom: 0.2rem !important;
}

/* Tighten bordered containers */
div[data-testid="stContainer"] {
    padding-top: 0rem !important;
    padding-bottom: 0.25rem !important;
}

/* Tighten bordered dashboard cards */
div[data-testid="stVerticalBlockBorderWrapper"] {
    padding-top: 0.15rem !important;
}

div[data-testid="stVerticalBlockBorderWrapper"] > div {
    padding-top: 0.15rem !important;
}

</style>
""", unsafe_allow_html=True)

st.markdown("""
<style>

/* Force dataframe/table headers to align consistently */
thead tr th {
    vertical-align: middle !important;
    text-align: center !important;
    padding-top: 6px !important;
    padding-bottom: 6px !important;
}

/* Keep table body aligned nicely */
tbody tr td {
    vertical-align: middle !important;
}

/* Make metric column centred */
td, th {
    line-height: 1.2 !important;
}

</style>
""", unsafe_allow_html=True)


TEAM_A = "Team A"
TEAM_B = "Team B"
TEAM_ROLE = "__team_role__"
MATCH_KEY = "__fixture_key__"
LEGACY_TEAM_A = {"ballintubber", "bt"}
EXPLICIT_TEAM_A = {"team a", "team_a", "team-a", "teama"}
EXPLICIT_TEAM_B = {"team b", "team_b", "team-b", "teamb", "opposition", "opp"}
NON_TEAM_VALUES = {"", "nan", "none", "<na>", "1st half", "2nd half"}


def team_key(value) -> str:
    """Normalise identity for matching, without editing the CSV team name."""
    key = "" if pd.isna(value) else " ".join(str(value).split()).casefold()
    return "ballintubber" if key in LEGACY_TEAM_A else key


def fixture_teams(df, team_col):
    fixtures = {}
    for match, events in df.groupby(MATCH_KEY, sort=False):
        names = {}
        for value in events[team_col]:
            key = team_key(value)
            if key not in NON_TEAM_VALUES:
                names.setdefault(key, str(value).strip())
        fixtures[match] = names
    return fixtures


HALF_START_HEADER = re.compile(
    r"^\s*\.?\s*(?:1st|2nd) half start:\s*"
    r"\d{1,2}:\d{2}\s+\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\s+(?P<fixture>.+?)\s*$",
    re.IGNORECASE,
)
FIXTURE_SEPARATOR = re.compile(r"\s+v(?:s)?\.?\s+", re.IGNORECASE)


def recorded_fixture_orders(df, summary_col, fixtures):
    """Read both clubs in recorder header order, only when they match the events."""
    if not summary_col:
        return {}
    orders = {}
    for match, events in df.groupby(MATCH_KEY, sort=False):
        names = fixtures[match]
        if len(names) != 2:
            continue
        candidates = set()
        for value in events[summary_col].dropna():
            header = HALF_START_HEADER.fullmatch(str(value))
            if not header:
                continue
            fixture_title = header["fixture"]
            for separator in FIXTURE_SEPARATOR.finditer(fixture_title):
                pair = (
                    team_key(fixture_title[:separator.start()]),
                    team_key(fixture_title[separator.end():]),
                )
                if set(pair) == set(names):
                    candidates.add(pair)
        # Contradictory start rows are not a basis for a confident assignment.
        if len(candidates) == 1:
            orders[match] = next(iter(candidates))
    return orders


def default_team_roles(names, recorded_order=None):
    """Prefer known roles, then the recorder's fixture heading, then a fallback."""
    keys = list(names)
    a = next((k for k in keys if k in EXPLICIT_TEAM_A), None)
    if a is None:
        a = next((k for k in keys if k in LEGACY_TEAM_A), None)
    b = next((k for k in keys if k in EXPLICIT_TEAM_B), None)
    if a is None and b is None and recorded_order is not None:
        return recorded_order
    if len(keys) <= 2:
        if a is None:
            a = next((k for k in keys if k != b), None)
        if b is None:
            b = next((k for k in keys if k != a), None)
    return a, b


def assign_team_roles(df, team_col, assignments):
    normalised_teams = df[team_col].map(team_key)
    return pd.Series([
        TEAM_A if a is not None and team == a
        else TEAM_B if b is not None and team == b
        else ""
        for match, team in zip(df[MATCH_KEY], normalised_teams)
        for a, b in [assignments[match]]
    ], index=df.index, dtype="object")


def ordered_matches(matches):
    return sorted(matches, key=lambda x: (0, int(x)) if x.isdigit() else (1, x.casefold()))


def sort_match_rows(frame):
    ranks = {key: i for i, key in enumerate(ordered_matches(frame[MATCH_KEY].unique()))}
    return frame.sort_values(MATCH_KEY, key=lambda values: values.map(ranks), kind="stable")


def safe_col_lookup(df: pd.DataFrame, candidates: list[str]) -> Optional[str]:
    lower_map = {c.lower(): c for c in df.columns}
    for candidate in candidates:
        if candidate.lower() in lower_map:
            return lower_map[candidate.lower()]
    return None


def first_existing(df: pd.DataFrame, groups: list[list[str]], required: bool = True) -> Optional[str]:
    for group in groups:
        found = safe_col_lookup(df, group)
        if found:
            return found
    if required:
        raise KeyError(f"Could not find any of these columns: {groups}")
    return None


def build_pitch_shapes() -> list[dict]:
    shapes: list[dict] = []
    line = dict(color="#E8E8E8", width=2)
    dashed = dict(color="#E8E8E8", width=2, dash="dash")

    x_left = 4.0
    x_right = 96.0

    pitch_len = 145.0
    pitch_wid = 80.0

    def sw(m: float) -> float:
        return (m / pitch_wid) * (x_right - x_left)

    def sy(m: float) -> float:
        return (m / pitch_len) * 100.0

    y13 = sy(13)
    y20 = sy(20)
    y45 = sy(45)
    y50 = 50.0
    y100_13 = 100.0 - y13
    y100_20 = 100.0 - y20
    y100_45 = 100.0 - y45


    large_w = sw(15.0)
    small_w = sw(10.5)
    goal_w = sw(6.5)
    cx = 50.0

    shapes.append(dict(type="rect", x0=x_left, y0=0, x1=x_right, y1=100, line=line))
    # --- Channel lines ---
    x_ch1 = x_left + (1/3) * (x_right - x_left)
    x_ch2 = x_left + (2/3) * (x_right - x_left)

    shapes.append(dict(
        type="line",
        x0=x_ch1, y0=0,
        x1=x_ch1, y1=100,
        line=dict(color="rgba(200,200,200,0.4)", width=2, dash="dash")
    ))

    shapes.append(dict(
        type="line",
        x0=x_ch2, y0=0,
        x1=x_ch2, y1=100,
        line=dict(color="rgba(200,200,200,0.4)", width=2, dash="dash")
    ))

    for y in [y13, y20, y45, y100_45, y100_20, y100_13]:
        shapes.append(dict(type="line", x0=x_left, y0=y, x1=x_right, y1=y, line=line))

    shapes.append(dict(type="line", x0=x_left, y0=y50, x1=x_right, y1=y50, line=dashed))

    shapes.append(dict(type="rect", x0=cx - large_w / 2, y0=0, x1=cx + large_w / 2, y1=y13, line=line))
    shapes.append(dict(type="rect", x0=cx - small_w / 2, y0=0, x1=cx + small_w / 2, y1=sy(4.5), line=line))
    shapes.append(dict(type="line", x0=cx - goal_w / 2, y0=0, x1=cx - goal_w / 2, y1=sy(1.0), line=line))
    shapes.append(dict(type="line", x0=cx + goal_w / 2, y0=0, x1=cx + goal_w / 2, y1=sy(1.0), line=line))

    shapes.append(dict(type="rect", x0=cx - large_w / 2, y0=y100_13, x1=cx + large_w / 2, y1=100, line=line))
    shapes.append(dict(type="rect", x0=cx - small_w / 2, y0=100 - sy(4.5), x1=cx + small_w / 2, y1=100, line=line))
    shapes.append(dict(type="line", x0=cx - goal_w / 2, y0=100, x1=cx - goal_w / 2, y1=100 - sy(1.0), line=line))
    shapes.append(dict(type="line", x0=cx + goal_w / 2, y0=100, x1=cx + goal_w / 2, y1=100 - sy(1.0), line=line))

    def ellipse_arc_path(
        cx0: float,
        cy0: float,
        rx: float,
        ry: float,
        start_deg: float,
        end_deg: float,
        steps: int = 120,
    ) -> str:
        pts = []
        for i in range(steps + 1):
            t = math.radians(start_deg + (end_deg - start_deg) * i / steps)
            x = cx0 + rx * math.cos(t)
            y = cy0 + ry * math.sin(t)
            pts.append((x, y))

        path = f"M {pts[0][0]},{pts[0][1]}"
        for x, y in pts[1:]:
            path += f" L {x},{y}"
        return path

        # Small D / semi-circle
    ry13 = sy(15.0)
    rx13 = ry13 * ((x_right - x_left) / 100)
    
    shapes.append(dict(type="path", path=ellipse_arc_path(cx, y20, rx13, ry13, 0, 180), line=line))
    shapes.append(dict(type="path", path=ellipse_arc_path(cx, y100_20, rx13, ry13, 180, 360), line=line))

    rx40 = sw(37.0)
    ry40 = sy(40.0)
    theta = math.degrees(math.asin(20.0 / 40.0))

    shapes.append(dict(type="path", path=ellipse_arc_path(cx, 0.0, rx40, ry40, theta, 180 - theta), line=line))
    shapes.append(dict(type="path", path=ellipse_arc_path(cx, 100.0, rx40, ry40, 180 + theta, 360 - theta), line=line))
    for shape in shapes:
        shape["layer"] = "below"

    return shapes


def club_labels(match_keys, match_names):
    def names_for_side(side):
        names = {}
        for match in match_keys:
            name = match_names[match][side]
            key = team_key(name)
            if key not in EXPLICIT_TEAM_A | EXPLICIT_TEAM_B | {"unassigned"}:
                names.setdefault(key, name)
        return list(names.values())

    def short_label(names, fallback):
        if not names:
            return fallback
        return " / ".join(names[:2]) + (f" + {len(names)-2} more" if len(names) > 2 else "")

    a, b = names_for_side(0), names_for_side(1)
    left = short_label(a, "Unnamed club (left)")
    right = short_label(b, "Unnamed club (right)")
    if left == right:
        left, right = f"{left} (left)", f"{right} (right)"
    return left, right


def add_pitch_labels(fig: go.Figure, goal_names) -> None:
    fig.add_annotation(
        x=50,
        y=0,
        text=f"{escape(goal_names[1])} GOAL" if goal_names[1] else "GOAL",
        showarrow=False,
        font=dict(
            size=18,
            color="rgba(255,255,255,0.55)"
        ),
    )

    fig.add_annotation(
        x=50,
        y=100,
        text=f"{escape(goal_names[0])} GOAL" if goal_names[0] else "GOAL",
        showarrow=False,
        font=dict(
            size=18,
            color="rgba(255,255,255,0.55)"
        ),
    )
    # Channel labels
    for x, label in [(19.33, "1"), (50, "2"), (80.67, "3")]:
        fig.add_annotation(
            x=x,
            y=2,
            text=label,
            showarrow=False,
            font=dict(size=22, color="rgba(220,220,220,0.45)"),
        )

        fig.add_annotation(
            x=x,
            y=98,
            text=label,
            showarrow=False,
            font=dict(size=22, color="rgba(220,220,220,0.45)"),
        )


def make_pitch_figure(title: str = "Pitch Map", goal_names=(None, None)) -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        title=title,
        shapes=build_pitch_shapes(),
        plot_bgcolor="#4A8242",
        paper_bgcolor="#4A8242",
        margin=dict(l=20, r=8, t=40, b=8),
        height=950,
        width=900,
        showlegend=False,
    )
    fig.update_xaxes(range=[3.5, 96.5], visible=False, fixedrange=True)
    fig.update_yaxes(range=[100, 0], visible=False, fixedrange=True, scaleanchor="x", scaleratio=1)
    add_pitch_labels(fig, goal_names)
    return fig


def normalize_outcome(value):
    if pd.isna(value) or str(value).strip().lower() in ["", "nan", "none"]:
        return None

    v = str(value).strip().lower()

    if "goal" in v:
        return "goal"
    if "2" in v and "point" in v:
        return "2 pointer"
    if "point" in v:
        return "point"
    if "wide" in v:
        return "wide"
    if "post" in v:
        return "off posts"
    if "45" in v or "65" in v:
        return "out for 45"
    if "save" in v or "saved" in v:
        return "saved"
    if "short" in v:
        return "short"
    if "turnover won" in v:
        return "turnover won"
    if "turnover lost" in v:
        return "turnover lost"
    if "won" in v:
        return "KO won"
    if "lost" in v:
        return "KO lost"
    if "free/pen conceded" in v:
        return "free conceded"

    return v


def event_palette() -> dict[str, str]:
    return {
        "goal": "#15FF00",
        "point": "#F5A300",
        "2 pointer": "#FFD700",
        "wide": "#FF3B30",
        "off posts": "#A8A8A8",
        "out for 45": "#20D5E8",
        "saved": "#1886F7",
        "short": "#E85BF7",
        "KO won": "#15FF00",
        "KO lost": "#FF3B30",
        "turnover won": "#15FF00",
        "turnover lost": "#FF3B30",
    }


def event_palette_all() -> dict[str, str]:
    return {
        "goal": "#00C853",
        "point": "#FFB300",
        "2 pointer": "#FFD700",
        "wide": "#F4511E",
        "off posts": "#90A4AE",
        "out for 45": "#00ACC1",
        "saved": "#1E88E5",
        "short": "#D81B60",
        "KO won": "#7CB342",
        "KO lost": "#E53935",
        "turnover won": "#43A047",
        "turnover lost": "#C62828",
        "free conceded": "#212121",
        "free/pen conceded": "#6D4C41",
    }


def add_numbered_markers(
    fig: go.Figure,
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    label_col: str,
    category_col: str,
    player_col: Optional[str] = None,
) -> None:
    palette = event_palette_all() if st.session_state.get("mode") == "All events" else event_palette()
    df = df.copy()

    df[category_col] = df[category_col].map(normalize_outcome)

    for category, group in df.groupby(category_col, dropna=False):
    
        if str(category).lower() == "point":
            color = "#FFFFFF"
        elif str(category).lower() == "2 pointer":
            color = "#FFA500"
        else:
            color = palette.get(str(category), "#000000")
    
        fig.add_trace(
            go.Scatter(
                x=group[x_col],
                y=group[y_col],
                mode=(
                    "markers+text"
                    if st.session_state.get("show_player_names", False)
                    else "markers"
                ),
                text=(
                    group[player_col]
                    .astype(str)
                    .apply(clean_player_name)
                    .apply(
                        lambda name: (
                            str(name)
                            if str(name).strip().isdigit()
                            else "".join(
                                word[0].upper() + "".join(
                                    char.upper()
                                    for char in word[1:]
                                    if char.isupper()
                                )
                                for word in str(name).split()
                                if word
                            )
                        )
                    )
                    if player_col and player_col in group.columns
                    else None
                ),
                textposition="top center",
                textfont=dict(
                    size=10,
                    color="yellow"
                ),
                name=str(category),
                marker=dict(
                    size=12,
                    sizemode="diameter",
                    sizemin=6,
                    color=color,
                    opacity=1.0,
                    line=dict(
                        color=group[cols["stat2"]].apply(
                            lambda x: "#000000" if pd.notna(x) and str(x).strip() != "" else "#FFFFFF"
                        ),
                        width=group[cols["stat2"]].apply(
                            lambda x: 2 if pd.notna(x) and str(x).strip() != "" else 2
                        )
                    )
                ),
                hoverinfo="text",
                hoverlabel=dict(font_size=14),
                customdata=group[
                    [label_col] + ([player_col] if player_col and player_col in group.columns else [])
                ].values,
                hovertemplate="Player=%{customdata[1]}<extra></extra>"
                if player_col and player_col in group.columns
                else "<extra></extra>",
            )
        )


def infer_columns(df: pd.DataFrame) -> dict[str, Optional[str]]:
    return {
        "x": first_existing(df, [["x_posn_%"], ["x_posn"], ["x"]]),
        "y": first_existing(df, [["y_posn_%"], ["y_posn"], ["y"]]),
        "team": first_existing(df, [["team"], ["team_name"], ["club"], ["side"]], required=False),
        "player": first_existing(df, [["player"], ["player_name"], ["name"]], required=False),
        "event": first_existing(df, [["event_type"], ["event"], ["action"]], required=False),
        "outcome": first_existing(df, [["outcome"], ["result"], ["event_outcome"], ["shot_result"], ["status"]], required=False),
        "number": first_existing(df, [["event_no"], ["event_number"], ["number"], ["id"]], required=False),
        "half": first_existing(df, [["half"], ["period"]], required=False),
        "time": first_existing(df, [["time"], ["match_time"], ["event_time"], ["timestamp"], ["minute"]], required=False),
        "match": first_existing(df, [["match"], ["match_name"], ["fixture"]], required=False),
        "match_no": first_existing(df, [["match_no"], ["match_number"], ["matchnum"], ["game_no"], ["game_number"]], required=False),
        "competition": first_existing(
            df,
            [["competition"], ["competition_name"], ["competition name"], ["competitionname"], ["comp"]],
            required=False
        ),
        "stat1": first_existing(df, [["Stat_1"], ["stat_1"], ["stat1"]], required=False),
        "stat2": first_existing(df, [["Stat_2"], ["stat_2"], ["stat2"]], required=False),
    }


def build_display_number(df: pd.DataFrame, number_col: Optional[str]) -> pd.Series:
    if number_col and number_col in df.columns:
        return df[number_col].astype(str)
    return pd.Series(range(1, len(df) + 1), index=df.index).astype(str)


def clean_player_name(value: str) -> str:
    if pd.isna(value):
        return "Unallocated"

    text = str(value).strip()

    if text.lower() in ["nan", "none", ""]:
        return "Unallocated"

    parts = text.split()

    if len(parts) >= 2 and parts[0].isdigit():
        cleaned = " ".join(parts[1:])
    else:
        cleaned = text

    if cleaned.strip().lower() in ["nan", "none", ""]:
        return "Unallocated"

    return cleaned


def build_player_scoring_table(
    plot_df: pd.DataFrame,
    cols: dict[str, Optional[str]],
    score_events: list[str],
    miss_events: list[str],
) -> Optional[pd.DataFrame]:
    if not (cols["player"] and cols["stat1"] and cols["team"]):
        return None

    player_scoring_df = plot_df.copy()
    player_scoring_df = player_scoring_df[
        player_scoring_df[TEAM_ROLE].eq(TEAM_A)
    ].copy()

    if player_scoring_df.empty:
        return None

    player_scoring_df["__player_clean__"] = player_scoring_df[cols["player"]].astype(str).apply(clean_player_name)
    player_scoring_df["__stat1_lower__"] = player_scoring_df[cols["stat1"]].astype(str).str.lower()

    shot_event_list = score_events + miss_events

    player_scoring_df = player_scoring_df[
        player_scoring_df["__stat1_lower__"].isin(shot_event_list)
    ].copy()

    if player_scoring_df.empty:
        return None

    player_summary = (
        player_scoring_df.groupby(["__player_clean__", "__stat1_lower__"])
        .size()
        .unstack(fill_value=0)
        .reset_index()
    )

    if player_summary.empty:
        return None

    for col_name in shot_event_list:
        if col_name not in player_summary.columns:
            player_summary[col_name] = 0

    player_summary["Shots"] = player_summary[shot_event_list].sum(axis=1)
    player_summary["Scores"] = player_summary[score_events].sum(axis=1)

    player_summary["Shot Efficiency"] = (
        player_summary["Scores"] / player_summary["Shots"].replace(0, pd.NA)
    ).fillna(0)

    player_summary["Shot Efficiency"] = (
        (player_summary["Shot Efficiency"] * 100).round(0).astype(int).astype(str) + "%"
    )

    player_summary = player_summary.sort_values(
        by=["Shots", "Scores"],
        ascending=[False, False]
    )

    player_summary = player_summary.rename(columns={
        "__player_clean__": "Player"
    })

    keep_cols = ["Player", "Shots", "Scores", "Shot Efficiency"]

    non_zero_cols = [
        col for col in player_summary.columns
        if col in keep_cols or player_summary[col].sum() > 0
    ]
    player_summary = player_summary[non_zero_cols]

    summary_cols = ["Shots", "Scores", "Shot Efficiency"]
    score_cols = [c for c in ["goal", "2 pointer", "point"] if c in player_summary.columns]
    miss_cols = [c for c in ["wide", "short", "off posts", "saved", "out for 45"] if c in player_summary.columns]

    ordered_cols = ["Player"] + summary_cols + score_cols + miss_cols
    ordered_cols = [c for c in ordered_cols if c in player_summary.columns]
    player_summary = player_summary[ordered_cols]

    player_summary["Player"] = (
        player_summary["Player"]
        .replace("nan", pd.NA)
        .fillna("Not Allocated")
    )

    return player_summary

def parse_match_minute(value):
    if pd.isna(value):
        return None

    text = str(value).strip()

    if ":" in text:
        parts = text.split(":")
        try:
            return int(parts[0]) + (int(parts[1]) / 60)
        except Exception:
            return None

    try:
        return float(text)
    except Exception:
        return None

def classify_score_source(
    score_idx,
    match_df,
    cols,
    return_event=False
):
    score_row = match_df.loc[score_idx]

    score_team = team_key(score_row[cols["team"]])
    score_half = str(score_row[cols["half"]]).strip().lower()
    score_event = str(score_row[cols["stat1"]]).strip().lower()
    score_time = str(
        score_row[cols["time"]]
    ).strip()

    try:
        score_minutes = int(
            score_time.split(":")[0]
        )
    except Exception:
        score_minutes = 99



    if not score_team or score_team in ["1st half", "2nd half"]:
        return "Review Needed"
        
    score_position = match_df.index.get_loc(score_idx)
    
    if (
        score_half == "1st half"
        and str(score_row[cols["time"]]).strip() == "00:53"
        and score_row[TEAM_ROLE] == TEAM_B
        and (
            match_df.loc[match_df[TEAM_ROLE].eq(TEAM_A), cols["team"]]
            .map(team_key)
            .isin(LEGACY_TEAM_A)
            .any()
        )
    ):
        return "Free Won"

    previous_df = match_df.iloc[:score_position].copy()

    previous_df = previous_df[
        previous_df[cols["half"]]
        .astype(str)
        .str.strip()
        .str.lower()
        .eq(score_half)
    ].copy()

    meaningful_previous = previous_df[
        previous_df[TEAM_ROLE].isin([TEAM_A, TEAM_B])
        & previous_df[cols["stat1"]].notna()
        & (
            previous_df[cols["team"]]
            .astype(str)
            .str.strip()
            .ne("")
        )
        & (
            previous_df[cols["stat1"]]
            .astype(str)
            .str.strip()
            .ne("")
        )
        & (
            ~previous_df[cols["team"]]
            .astype(str)
            .str.strip()
            .str.lower()
            .isin([
                "1st half",
                "2nd half"
            ])
        )
    ].copy()

    if meaningful_previous.empty and score_minutes < 2:
        return "Won Throw-In"

    if meaningful_previous.empty and score_minutes < 2:
        return "Won Throw-In"

    if score_position <= 1 and meaningful_previous.empty:
        return "Won Throw-In"

    if meaningful_previous.empty:
        score_time = str(
            score_row[cols["time"]]
        ).strip()

        score_minutes = 99

        try:
            score_minutes = int(
                score_time.split(":")[0]
            )
        except Exception:
            score_minutes = 99

        if score_minutes < 2:
            return "Won Throw-In"

        last_previous_event = (
            str(previous_df.iloc[-1][cols["stat1"]])
            .strip()
            .lower()
            if not previous_df.empty
            else ""
        )

        if (
            "free" in last_previous_event
            and "conceded" in last_previous_event
        ):
            return "Free Won"

        return "Won Throw-In"


    for _, row in meaningful_previous.iloc[::-1].iterrows():
    
        source_row = row
    
        event = str(row[cols["stat1"]]).strip().lower()
        team = team_key(row[cols["team"]])

        same_team = team == score_team
        opposition_team = team != score_team

        # Opposition short directly gives possession to scoring team
        if "short" in event and opposition_team:
        
            if return_event:
                return (
                    "Short Won",
                    source_row
                )
        
            return "Short Won"

        # Same-team short is continuation of possession
        if "short" in event and same_team:
            continue
        # Same-team shot retained (saved / off post / 45) - possession continues
        if same_team and (
            "saved" in event
            or "off posts" in event
            or "out for 45" in event
        ):
            continue
        # Frees do not automatically create source.
        # Keep tracing back through free sequences.
        # If there is no earlier possession source in this half,
        # the free itself is the source.
        if "free" in event and "conceded" in event:
            row_position = meaningful_previous.index.get_loc(row.name)
            earlier_events = meaningful_previous.iloc[:row_position]

            if earlier_events.empty:
                return "Free Won"

            continue

        # Same-team turnover won
        if event == "turnover won" and same_team:

            if return_event:
                return (
                    "Turnover Won",
                    source_row
                )

            return "Turnover Won"
            
        # Opposition turnover lost
        if event == "turnover lost" and opposition_team:

            if return_event:
                return (
                    "Turnover Won",
                    source_row
                )

            return "Turnover Won"
            return "Turnover Won"

        # Same-team own kickout retained
        if "kick out won" in event and same_team:
        
            if return_event:
                return (
                    "Own Kickout Won",
                    source_row
                )

            return "Own Kickout Won"

        # Opposition kickout lost
        if "kick out lost" in event and opposition_team:
      
            if return_event:
                return (
                    "Other Team’s Kickout Won",
                    source_row
                )

            return "Other Team’s Kickout Won"

        # If previous clear possession was opposition and no transfer was logged
        if opposition_team and event in [
              "point", "point from free", "point from 45",
            "2 pointer", "2 pointer from free",
            "goal", "goal from free", "goal from penalty",
            "wide", "wide from free",
            "saved", "saved from free",
            "off posts", "off posts from free",
            "out for 45", "out for 45 from free"
        ]:

            if return_event:
                return (
                    "Turnover Won",
                    source_row
                )

            return "Turnover Won"
    if not meaningful_previous.empty:
        first_previous = meaningful_previous.iloc[0]

        first_previous_event = str(
            first_previous[cols["stat1"]]
        ).strip().lower()

        first_previous_team = team_key(first_previous[cols["team"]])

        first_previous_time = parse_match_minute(
            first_previous[cols["time"]]
        )

        if (
            first_previous_team == score_team
            and first_previous_event in [
                "saved",
                "saved from free",
                "short",
                "short from free",
                "off posts",
                "off posts from free",
                "out for 45",
                "out for 45 from free"
            ]
            and first_previous_time is not None
            and first_previous_time < 2
        ):
            return "Won Throw-In"

    return "Review Needed"

def render_stat_bar(
    left_label,
    right_label,
    metric,
    left_value,
    right_value,
    left_colour="#D83A32",
    right_colour="#D9D9D9"
):
    try:
        def extract_bar_value(value):
            value_text = str(value).strip()

            if "(" in value_text and "%" in value_text:
                return float(
                    value_text
                    .rsplit("(", 1)[1]
                    .replace(")", "")
                    .replace("%", "")
                    .strip()
                )

            return float(value_text.replace("%", "").strip())

        left_num = extract_bar_value(left_value)
        right_num = extract_bar_value(right_value)

        total = left_num + right_num
        left_pct = 50 if total == 0 else (left_num / total) * 100

    except Exception:
        return

    st.html(
        f"""
        <div style="margin-bottom:3px;">
            <div style="display:grid;grid-template-columns:45px 1fr 45px;align-items:center;margin-bottom:1px;font-size:12px;font-weight:700;">
                <div style="text-align:left;">{left_value}</div>
                <div style="text-align:center;">{metric}</div>
                <div style="text-align:right;">{right_value}</div>
            </div>

            <div style="height:6px;background:#EFEFEF;border-radius:6px;overflow:hidden;display:flex;">
                <div style="width:{left_pct:.1f}%;background:{left_colour};"></div>
                <div style="width:{100-left_pct:.1f}%;background:{right_colour};"></div>
            </div>
        </div>
        """
    )
# st.title("Gaelic Football Pitch Maps")
# st.caption("Pitch layout matched to your Scores Stats Plus screenshots. Uses x_posn_% left→right and y_posn_% top→bottom.")

uploaded = st.file_uploader("Upload GAAScores match events CSV", type=["csv"])

if uploaded is None:
    st.markdown("## Gaelic Football Match Analysis App")

    st.markdown("""
    Upload your GAAScores match events CSV to generate:

    - Pitch maps by event type
    - Shot and scoring analysis
    - Kickout and turnover analysis
    - Player breakdown tables

    The app works best with CSV exports from GAAScores / Scores Stats Plus style match data.
    """)

    st.info("Upload a CSV file to begin.")
    st.stop()

try:
    df = pd.read_csv(uploaded)
except UnicodeDecodeError:
    uploaded.seek(0)
    df = pd.read_csv(uploaded, encoding="latin1")

cols = infer_columns(df)
if df.empty or not cols["team"]:
    st.info("Upload a CSV with at least one match event and a Team column.")
    st.stop()

# Keep original values for the filters and source-event detail. Role assignment
# is per fixture and happens before any filters can hide one side.
original_match_col = cols["match_no"] or cols["match"]
if original_match_col:
    df[MATCH_KEY] = df[original_match_col].fillna("Unlabelled match").astype(str)
else:
    df[MATCH_KEY] = "Selected match"
cols["match_no"] = MATCH_KEY
fixtures = fixture_teams(df, cols["team"])
summary_col = first_existing(df, [["summary"]], required=False)
recorded_orders = recorded_fixture_orders(df, summary_col, fixtures)
assignments = {
    key: default_team_roles(names, recorded_orders.get(key))
    for key, names in fixtures.items()
}

override_key = repr(("role_overrides", uploaded.file_id))
if override_key not in st.session_state:
    st.session_state[override_key] = {}
assignments.update(st.session_state[override_key])

with st.sidebar.expander("Team A / Team B assignment"):
    fixture = st.selectbox(
        "Match to check or change", ordered_matches(fixtures),
        index=len(fixtures) - 1, key=repr(("role_fixture", uploaded.file_id))
    )
    names = fixtures[fixture]
    if set(names) & (LEGACY_TEAM_A | EXPLICIT_TEAM_A | EXPLICIT_TEAM_B):
        st.caption("Default: known team roles. Ballintubber (or BT) is Team A in historical files.")
    elif fixture in recorded_orders:
        st.caption("Default: club order in the recording app’s match heading. You can override it here.")
    else:
        st.caption("No matching match heading. Confirm Team A is Team 1 from the recording app before using the pitch map.")
    default_a, default_b = assignments[fixture]
    options_a = [None, *names]
    team_a = st.selectbox(
        TEAM_A, options_a, index=options_a.index(default_a),
        format_func=lambda key: names[key] if key is not None else "Unassigned",
        key=repr(("role_a", uploaded.file_id, fixture))
    )
    options_b = [None, *(key for key in names if key != team_a)]
    if default_b == team_a and len(names) == 2:
        default_b = next(key for key in names if key != team_a)
    team_b = st.selectbox(
        TEAM_B, options_b, index=options_b.index(default_b) if default_b in options_b else 0,
        format_func=lambda key: names[key] if key is not None else "Unassigned",
        key=repr(("role_b", uploaded.file_id, fixture, team_a))
    )
    # Retain overrides when selecting a different match during this session.
    st.session_state[override_key][fixture] = (team_a, team_b)
    assignments[fixture] = (team_a, team_b)
df[TEAM_ROLE] = assign_team_roles(df, cols["team"], assignments)
if any(len(names) > 2 and None in assignments[key] for key, names in fixtures.items()):
    st.sidebar.warning("Some matches have more than two team names. Assign both roles explicitly to compare them.")

match_names = {
    key: (
        fixtures[key].get(a, "Unassigned"),
        fixtures[key].get(b, "Unassigned"),
    )
    for key, (a, b) in assignments.items()
}

plot_df = df.copy()
plot_df["__original_event_number__"] = build_display_number(plot_df, cols["number"])


if cols["outcome"] is None and cols["stat1"] is not None:
    plot_df["__plot_category__"] = plot_df[cols["stat1"]].astype(str)
    cols["outcome"] = "__plot_category__"
elif cols["outcome"] is None and cols["event"] is not None:
    plot_df["__plot_category__"] = plot_df[cols["event"]].astype(str)
    cols["outcome"] = "__plot_category__"
elif cols["outcome"] is None:
    plot_df["__plot_category__"] = "event"
    cols["outcome"] = "__plot_category__"

st.sidebar.header("Filters")

match_display_choices = []
team_choices = []
player_choices = []
half_choice = "All"
shot_type_filter = "All"

with st.sidebar.form("filter_form"):

    st.markdown("### Match Filters")

    if cols["competition"]:
        competitions = sorted(
            plot_df[cols["competition"]]
            .dropna()
            .astype(str)
            .loc[lambda s: s.str.strip() != ""]
            .unique()
            .tolist()
        )

        competition_choices = st.multiselect(
            "Competition",
            competitions
        )

        if competition_choices:
            plot_df = plot_df[
                plot_df[cols["competition"]]
                .astype(str)
                .isin(competition_choices)
            ]

    available_matches = ordered_matches(plot_df[MATCH_KEY].unique())
    match_labels = {
        f"{match} · {match_names[match][0]} v {match_names[match][1]}": match
        for match in available_matches
    }
    if match_labels:
        match_picker_labels = {key: label for label, key in match_labels.items()}
        match_display_choices = st.multiselect(
            "Match Number", available_matches, default=[available_matches[-1]],
            format_func=match_picker_labels.__getitem__,
            key=repr(("match_filter", uploaded.file_id, tuple(available_matches))),
        )

    if match_display_choices:
        plot_df = plot_df[plot_df[MATCH_KEY].isin(match_display_choices)]

    filtered_matches = plot_df[MATCH_KEY].unique()
    analysis_a, analysis_b = club_labels(filtered_matches, match_names)

    if cols["team"]:
        teams = sorted([
            t for t in plot_df[cols["team"]].dropna().astype(str).unique().tolist()
            if t.lower() not in ["1st half", "2nd half"]
        ])

        team_choices = st.multiselect("Team", teams)

        if team_choices:
            plot_df = plot_df[plot_df[cols["team"]].astype(str).isin(team_choices)]

    st.markdown("---")
    st.markdown("### Map Options")

    mode = st.radio(
        "Map type",
        ["All events", "Shots", "Kickouts", "Turnovers"],
        index=0
    )

    st.session_state["mode"] = mode

    if cols["player"]:
        plot_df["__player_clean__"] = plot_df[cols["player"]].astype(str).apply(clean_player_name)

        player_source_df = plot_df.copy()

        if cols["stat1"]:
            stat1_for_players = player_source_df[cols["stat1"]].astype(str).str.lower()

            if mode == "Shots":
                player_source_df = player_source_df[
                    stat1_for_players.str.contains(
                        "goal|point|2 point|wide|short|post|saved",
                        na=False
                    )
                ]
            elif mode == "Kickouts":
                player_source_df = player_source_df[
                    stat1_for_players.str.contains("kick ?out", na=False)
                ]
            elif mode == "Turnovers":
                player_source_df = player_source_df[
                    stat1_for_players.str.contains("turnover", na=False)
                ]

        players = sorted(
            player_source_df["__player_clean__"]
            .dropna()
            .loc[lambda s: s.astype(str).str.strip() != ""]
            .unique()
            .tolist()
        )

        st.caption("Only players with events matching current filters are shown")

        player_choices = st.multiselect("Player", players)

        if player_choices:
            plot_df = plot_df[plot_df["__player_clean__"].isin(player_choices)]

    if cols["half"]:
        halves = ["All"] + sorted(plot_df[cols["half"]].dropna().astype(str).unique().tolist())

        half_choice = st.selectbox("Half", halves)

        if half_choice != "All":
            plot_df = plot_df[plot_df[cols["half"]].astype(str) == half_choice]

    analysis_df = plot_df.copy()

    if mode == "Shots" and cols["stat1"] and cols["stat2"]:
        shot_type_filter = st.selectbox(
            "Shot Type",
            ["All", "From Play", "From Placed"]
        )

    if cols["stat1"]:
        stat1_series = plot_df[cols["stat1"]].astype(str).str.lower()

        if mode == "Shots":
            shot_mask = stat1_series.str.contains(
                "goal|point|2 point|wide|short|post|saved|45",
                na=False
            )
            
            plot_df = plot_df[shot_mask]

            if cols["stat2"]:
                stat2_filled = plot_df[cols["stat2"]].fillna("").astype(str).str.strip() != ""

                if shot_type_filter == "From Play":
                    plot_df = plot_df[~stat2_filled]
                elif shot_type_filter == "From Placed":
                    plot_df = plot_df[stat2_filled]

        elif mode == "Kickouts":
            plot_df = plot_df[
                plot_df[cols["stat1"]].astype(str).str.lower().str.contains("kick ?out", na=False)
            ]

        elif mode == "Turnovers":
            to_mask = stat1_series.str.contains("turnover", na=False)
            plot_df = plot_df[to_mask]

    outcomes = ["All"] + sorted(plot_df[cols["outcome"]].dropna().map(normalize_outcome).astype(str).unique().tolist())

    outcome_choice = st.selectbox("Outcome", outcomes)

    if outcome_choice != "All":
        plot_df = plot_df[plot_df[cols["outcome"]].map(normalize_outcome) == outcome_choice]

    apply_filters = st.form_submit_button("Apply filters")
with st.sidebar.expander("Dashboard Options", expanded=False):
    st.markdown("**General Play**")

    show_to_won = st.checkbox(
        "TO Won",
        value=True,
        key="dashboard_show_to_won"
    )

    show_frees_conceded = st.checkbox(
        "Frees Conceded",
        value=True,
        key="dashboard_show_frees_conceded"
    )

    show_yellow_cards = st.checkbox(
        "Yellow Cards",
        value=True,
        key="dashboard_show_yellow_cards"
    )

    show_black_cards = st.checkbox(
        "Black Cards",
        value=True,
        key="dashboard_show_black_cards"
    )

    show_red_cards = st.checkbox(
        "Red Cards",
        value=True,
        key="dashboard_show_red_cards"
    )
    show_short_kickouts = st.checkbox(
        "Short Kickouts",
        value=True,
        key="dashboard_show_short_kickouts"
    )

filters_applied = (
    len(match_display_choices) > 0 or
    len(team_choices) > 0 or
    len(player_choices) > 0 or
    half_choice != "All" or
    shot_type_filter != "All"
)

plot_df["__plot_number__"] = range(1, len(plot_df) + 1)

tab0, tab1, tab2, tab3, tab4 = st.tabs([
    "Match Dashboard",
    "Pitch Map",
    "Scoring Analysis",
    "Non-Scoring Analysis",
    "Source of Score"
])

plot_df[cols["x"]] = pd.to_numeric(plot_df[cols["x"]], errors="coerce").fillna(-1)
plot_df[cols["y"]] = pd.to_numeric(plot_df[cols["y"]], errors="coerce").fillna(-1)

plot_df = plot_df[
    (
        (plot_df[cols["x"]] >= 0) & (plot_df[cols["x"]] <= 100) &
        (plot_df[cols["y"]] >= 0) & (plot_df[cols["y"]] <= 100)
    )
    |
    (
        (plot_df[cols["x"]] == -1) & (plot_df[cols["y"]] == -1)
    )
]

x_left = 4.0
x_right = 96.0

plot_df["__x_plot__"] = x_left + (plot_df[cols["x"]] / 100.0) * (x_right - x_left)
plot_df["__y_plot__"] = plot_df[cols["y"]]

plot_df.loc[
    (plot_df[cols["x"]] == -1) | (plot_df[cols["y"]] == -1),
    ["__x_plot__", "__y_plot__"]

] = pd.NA

plot_df["__plot_number__"] = range(1, len(plot_df) + 1)
# c1, c2 = st.columns(2)
# c1.metric("Raw events", len(df))
# c2.metric("Plotted events", len(plot_df))

with tab0:
    st.markdown("## Match Dashboard")

    dashboard_df = df.copy()
   

    if cols["match_no"] and match_display_choices:
        dashboard_df = dashboard_df[
            dashboard_df[cols["match_no"]]
            .astype(str)
            .isin(match_display_choices)
        ].copy()

    # --- Timeline prep after match filter ---
    timeline_df = dashboard_df.copy()

    if cols.get("time"):
        timeline_df["__minute__"] = (
            timeline_df[cols["time"]]
            .apply(parse_match_minute)
        )

    if cols.get("stat1"):
        timeline_df["__event_lower__"] = (
            timeline_df[cols["stat1"]]
            .astype(str)
            .str.lower()
        )

    dashboard_matches = dashboard_df[MATCH_KEY].unique()
    dashboard_a, dashboard_b = club_labels(dashboard_matches, match_names)
    selected_match_text = f"{dashboard_a} v {dashboard_b}"
    if len(dashboard_matches) > 1:
        selected_match_text += f" · {len(dashboard_matches)} matches combined"
    team_a_goals = 0
    team_a_points = 0
    team_b_goals = 0
    team_b_points = 0
    team_a_one_pointers = team_a_two_pointers = 0
    team_b_one_pointers = team_b_two_pointers = 0

    if (
        cols["team"]
        and cols["stat1"]
        and not dashboard_df.empty
    ):

        team_series = dashboard_df[TEAM_ROLE]

        team_a_df = dashboard_df[
            team_series.eq(TEAM_A)
        ].copy()

        team_b_df = dashboard_df[
            team_series.eq(TEAM_B)
        ].copy()

        team_a_events = team_a_df[cols["stat1"]].astype(str).str.lower()
        team_b_events = team_b_df[cols["stat1"]].astype(str).str.lower()

        team_a_goals = team_a_events.eq("goal").sum()
        team_a_one_pointers = team_a_events.eq("point").sum()
        team_a_two_pointers = team_a_events.eq("2 pointer").sum()

        team_a_points = (
            team_a_one_pointers
            + (team_a_two_pointers * 2)
        )

        team_b_goals = team_b_events.eq("goal").sum()
        team_b_one_pointers = team_b_events.eq("point").sum()
        team_b_two_pointers = team_b_events.eq("2 pointer").sum()

        team_b_points = (
            team_b_one_pointers
            + (team_b_two_pointers * 2)
        )

    scoreline_text = (
        f"{team_a_goals}-{team_a_points} "
        f"v "
        f"{team_b_goals}-{team_b_points}"
    )

    team_a_total_points = (
        team_a_goals * 3
        + team_a_one_pointers
        + team_a_two_pointers * 2
    )

    team_b_total_points = (
        team_b_goals * 3
        + team_b_one_pointers
        + team_b_two_pointers * 2
    )

    st.markdown(f"### {selected_match_text}")
    st.markdown(f"#### Score: {scoreline_text}")
    st.caption(
        f"Score check: {dashboard_a} {team_a_total_points} pts | "
        f"{dashboard_b} "
        f"{team_b_total_points} pts"
    )

    st.markdown("---")
    left_col, mid_col, right_col = st.columns([1.2, 1.0, 0.9])

    with left_col:
        with st.container(border=True):
  
            st.markdown(
                """
                <div style="
                    border:1px solid #D9DDE3;
                    border-radius:7px;
                    padding:0px 0px;
                    margin-top:-12px;
                    margin-bottom:6px;
                ">
                    <h3 style="margin:0;">Scoring</h3>
                </div>
                """,
                unsafe_allow_html=True
            )
    
            scoring_df = dashboard_df.copy()
    
            if cols["team"] and cols["stat1"] and cols["stat2"]:
    
    
                scoring_df["__stat1_lower__"] = (
                    scoring_df[cols["stat1"]]
                    .astype(str)
                    .str.lower()
                )
    
                scoring_df["__is_placed__"] = (
                    scoring_df[cols["stat2"]]
                    .fillna("")
                    .astype(str)
                    .str.strip() != ""
                )
    
                team_a_scoring_df = scoring_df[
                    scoring_df[TEAM_ROLE].eq(TEAM_A)
                ].copy()
    
                team_b_scoring_df = scoring_df[
                    scoring_df[TEAM_ROLE].eq(TEAM_B)
                ].copy()
    
                scoring_metrics = [
                    ("Goals", "goal"),
                    ("2 Pointers", "2 pointer"),
                    ("Points", "point"),
                    ("Wides", "wide"),
                    ("Out for 45", "out for 45"),
                    ("Off Posts", "off posts"),
                    ("Saved", "saved"),
                    ("Saved out for 45", "saved out for 45"),
                    ("Short", "short")
                ]
    
                score_events = ["goal", "2 pointer", "point"]
    
                shot_events = [
                    "goal", "2 pointer", "point",
                    "wide", "out for 45", "off posts",
                    "saved", "saved out for 45", "short"
                ]
    
                def count_event(df, event_name):
                    return (
                        df["__stat1_lower__"]
                        .eq(event_name)
                        .sum()
                    )
    
                def count_events(df, event_list):
                    return (
                        df["__stat1_lower__"]
                        .isin(event_list)
                        .sum()
                    )
    
                def count_from_play(df, event_list):
                    return (
                        df["__stat1_lower__"].isin(event_list)
                        & (~df["__is_placed__"])
                    ).sum()
    
                def count_from_placed(df, event_list):
                    return (
                        df["__stat1_lower__"].isin(event_list)
                        & (df["__is_placed__"])
                    ).sum()
    
                rows = []
    
                for label, event_name in scoring_metrics:
                    
                    rows.append({
                        TEAM_A: count_event(team_a_scoring_df, event_name),
                        "Metric": label,
                        TEAM_B: count_event(team_b_scoring_df, event_name)
                    })
    
                team_a_total_shots = count_events(team_a_scoring_df, shot_events)
                team_b_total_shots = count_events(team_b_scoring_df, shot_events)
    
                team_a_scores = count_events(team_a_scoring_df, score_events)
                team_b_scores = count_events(team_b_scoring_df, score_events)
    
                team_a_scores_play = count_from_play(team_a_scoring_df, score_events)
                team_b_scores_play = count_from_play(team_b_scoring_df, score_events)
    
                team_a_scores_placed = count_from_placed(team_a_scoring_df, score_events)
                team_b_scores_placed = count_from_placed(team_b_scoring_df, score_events)
    
                team_a_shots_play = count_from_play(team_a_scoring_df, shot_events)
                team_b_shots_play = count_from_play(team_b_scoring_df, shot_events)
    
                team_a_shots_placed = count_from_placed(team_a_scoring_df, shot_events)
                team_b_shots_placed = count_from_placed(team_b_scoring_df, shot_events)
    
                rows.extend([
                    {
                        TEAM_A: team_a_total_shots,
                        "Metric": "Total Shots",
                        TEAM_B: team_b_total_shots
                    },
                    {
                        TEAM_A: team_a_scores,
                        "Metric": "Scores",
                        TEAM_B: team_b_scores
                    },
                    {
                        TEAM_A: team_a_shots_play,
                        "Metric": "Shots from Play",
                        TEAM_B: team_b_shots_play
                    },
                    {
                        TEAM_A: team_a_scores_play,
                        "Metric": "Scores from Play",
                        TEAM_B: team_b_scores_play
                    },
                    {
                        TEAM_A: (
                            f"{team_a_scores_play / team_a_shots_play:.0%}"
                            if team_a_shots_play > 0 else "0%"
                        ),
                        "Metric": "Shot Efficiency from Play",
                        TEAM_B: (
                            f"{team_b_scores_play / team_b_shots_play:.0%}"
                            if team_b_shots_play > 0 else "0%"
                        )
                    },
                    {
                        TEAM_A: team_a_shots_placed,
                        "Metric": "Shots from Placed",
                        TEAM_B: team_b_shots_placed
                    },
                    {
                        TEAM_A: team_a_scores_placed,
                        "Metric": "Scores from Placed",
                        TEAM_B: team_b_scores_placed
                    },
                    {
                        TEAM_A: (
                            f"{team_a_scores_placed / team_a_shots_placed:.0%}"
                            if team_a_shots_placed > 0 else "0%"
                        ),
                        "Metric": "Shot Efficiency from Placed",
                        TEAM_B: (
                            f"{team_b_scores_placed / team_b_shots_placed:.0%}"
                            if team_b_shots_placed > 0 else "0%"
                        )
                    }
                ])
    

                scoring_table = pd.DataFrame(rows)


                scoring_table = scoring_table[
                    ~(
                        (scoring_table[TEAM_A] == 0)
                        & (scoring_table[TEAM_B] == 0)
                    )
                ].copy()

                st.markdown(
                    f"""
                    <div style="
                        display:flex;
                        justify-content:space-between;
                        font-weight:700;
                        font-size:13px;
                        margin-bottom:12px;
                        text-transform:uppercase;
                    ">
                        <span>{escape(dashboard_a)}</span>
                        <span>{escape(dashboard_b)}</span>
                    </div>
                    """,
                    unsafe_allow_html=True
                )

                for _, row in scoring_table.iterrows():
                    render_stat_bar(
                        TEAM_A,
                        TEAM_B,
                        row["Metric"],
                        row[TEAM_A],
                        row[TEAM_B]
                    )
    
        
    with mid_col:
        with st.container(border=True):

            st.markdown(
                """
                <div style="margin-top:-0.7rem; margin-bottom:0.45rem;">
                    <h3 style="margin:0;">General Play</h3>
                </div>
                """,
                unsafe_allow_html=True
            )

            gp_df = dashboard_df.copy()

            if cols["team"] and cols["stat1"]:


                team_a_df = gp_df[
                    gp_df[TEAM_ROLE].eq(TEAM_A)
                ].copy()

                team_b_df = gp_df[
                    gp_df[TEAM_ROLE].eq(TEAM_B)
                ].copy()

                def calc_team_metrics(team_df):
                    to_won = (
                        team_df[cols["stat1"]]
                        .astype(str)
                        .str.lower()
                        .eq("turnover won")
                        .sum()
                    )

                    to_lost = (
                        team_df[cols["stat1"]]
                        .astype(str)
                        .str.lower()
                        .eq("turnover lost")
                        .sum()
                    )

                    net_to = to_won - to_lost

                    return {
                        "to_won": to_won,
                        "to_lost": to_lost,
                        "net_to": net_to,
    
                        "frees_conceded": (
                            team_df[cols["stat1"]]
                            .astype(str)
                            .str.lower()
                            .eq("free conceded")
                            .sum()
                        ),
    
                        "yellow_cards": (
                            team_df[cols["stat2"]]
                            .astype(str)
                            .str.lower()
                            .eq("yellow card")
                            .sum()
                        ),
        
                        "black_cards": (
                        team_df[cols["stat2"]]
                        .astype(str)
                        .str.lower()
                        .eq("black card")
                        .sum()
                    ),
    
                        "red_cards": (
                            team_df[cols["stat2"]]
                            .astype(str)
                            .str.strip()
                            .str.lower()
                            .str.startswith("red card")
                            .sum()
                        )
                    }

                team_a_metrics = calc_team_metrics(team_a_df)
                team_b_metrics = calc_team_metrics(team_b_df)

                team_b_metrics["to_won"] = team_a_metrics["to_lost"]
                team_b_metrics["to_lost"] = team_a_metrics["to_won"]
                team_b_metrics["net_to"] = team_a_metrics["to_lost"] - team_a_metrics["to_won"]

                comparison_df = pd.DataFrame({
                    TEAM_A: [
                        team_a_metrics["to_won"],
                        team_a_metrics["frees_conceded"],
                        team_a_metrics["yellow_cards"],
                        team_a_metrics["black_cards"],
                        team_a_metrics["red_cards"]
                    ],
                    "Metric": [
                        "TO Won",
                        "Frees Conceded",
                        "Yellow Cards",
                        "Black Cards",
                        "Red Cards"
                    ],
                    TEAM_B: [
                        team_b_metrics["to_won"],
                        team_b_metrics["frees_conceded"],
                        team_b_metrics["yellow_cards"],
                        team_b_metrics["black_cards"],
                        team_b_metrics["red_cards"]
                    ]
                })
                comparison_df[TEAM_A] = comparison_df[TEAM_A].astype(str)
                comparison_df[TEAM_B] = (
                    comparison_df[TEAM_B].astype(str)
                )
                general_play_visibility = {
                    "TO Won": show_to_won,
                    "Frees Conceded": show_frees_conceded,
                    "Yellow Cards": show_yellow_cards,
                    "Black Cards": show_black_cards,
                    "Red Cards": show_red_cards
                }

                comparison_df = comparison_df[
                    comparison_df["Metric"].map(general_play_visibility).fillna(True)
                ].copy()


        st.markdown(
            f"""
            <div style="
                display:flex;
                justify-content:space-between;
                font-weight:700;
                font-size:13px;
                margin-bottom:6px;
                text-transform:uppercase;
            ">
                <span>{escape(dashboard_a)}</span>
                <span>{escape(dashboard_b)}</span>
            </div>
            """,
            unsafe_allow_html=True
        )

        for _, row in comparison_df.iterrows():
            render_stat_bar(
                TEAM_A,
                TEAM_B,
                row["Metric"],
                row[TEAM_A],
                row[TEAM_B]
            )

        st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

        st.markdown("### Scorers")

        scorers_df = dashboard_df.copy()

        scorers_df["__player_clean__"] = (
            scorers_df[cols["player"]]
            .astype(str)
            .apply(clean_player_name)
        )

        scorers_df["__stat1_lower__"] = (
            scorers_df[cols["stat1"]]
            .astype(str)
            .str.lower()
        )

        scorers_df = scorers_df[
            scorers_df["__stat1_lower__"]
            .isin([
                "goal",
                "point",
                "2 pointer"
            ])
        ].copy()

        def build_team_scorers(team_df):
            if team_df.empty:
                return pd.DataFrame(
                    columns=["Player", "Score"]
                )

            scorer_table = (
                team_df
                .groupby("__player_clean__")
                .agg(
                    Goals=(
                        "__stat1_lower__",
                        lambda x: x.eq("goal").sum()
                    ),
                    OnePointers=(
                        "__stat1_lower__",
                        lambda x: x.eq("point").sum()
                    ),
                    TwoPointers=(
                        "__stat1_lower__",
                        lambda x: x.eq("2 pointer").sum()
                    )
                )
                .reset_index()
            )

            scorer_table["Points"] = (
                scorer_table["OnePointers"]
                + scorer_table["TwoPointers"] * 2
            )

            scorer_table["TotalPoints"] = (
                scorer_table["Goals"] * 3
                + scorer_table["Points"]
            )

            scorer_table["Score"] = scorer_table.apply(
                lambda row:
                f"{int(row['Goals'])}-{int(row['Points']):02d} "
                f"({int(row['TotalPoints'])})",
                axis=1
            )

            scorer_table = scorer_table.rename(
                columns={
                    "__player_clean__": "Player"
                }
            )

            scorer_table = scorer_table.sort_values(
                by="TotalPoints",
                ascending=False
            )

            return scorer_table[
                ["Player", "Score"]
            ].reset_index(drop=True)

        team_a_scorers = build_team_scorers(
            scorers_df[
                scorers_df[TEAM_ROLE].eq(TEAM_A)
            ].copy()
        )

        team_b_scorers = build_team_scorers(
            scorers_df[scorers_df[TEAM_ROLE].eq(TEAM_B)].copy()
        )

        scorers_display = pd.concat(
            [
                team_a_scorers.rename(
                    columns={
                        "Player": dashboard_a,
                        "Score": f"{dashboard_a} Score"
                    }
                ),
                team_b_scorers.rename(
                    columns={
                        "Player": dashboard_b,
                        "Score": f"{dashboard_b} Score"
                    }
                )
            ],
            axis=1
        ).fillna("")

        st.dataframe(
            scorers_display,
            hide_index=True,
            use_container_width=True,
            height=308
        )        
    
    with right_col:
        with st.container(border=True):
    
            st.markdown(
                """
                <div style="
                    border:1px solid #D9DDE3;
                    border-radius:7px;
                    padding:0px 0px;
                    margin-top:-12px;
                    margin-bottom:6px;
                ">
                    <h3 style="margin:0;">Kickouts</h3>
                </div>
                """,
                unsafe_allow_html=True
            )
    
            ko_df = dashboard_df.copy()
    
            if cols["stat1"] and cols["team"]:
    
                ko_df["__stat1_lower__"] = (
                    ko_df[cols["stat1"]]
                    .astype(str)
                    .str.lower()
                )
    
                ko_df = ko_df[
                    ko_df["__stat1_lower__"]
                    .str.contains("kick ?out", na=False)
                ]
    
                ko_df = ko_df[ko_df[TEAM_ROLE].isin([TEAM_A, TEAM_B])].copy()
                if not ko_df.empty:
    
    
                    ko_df["__is_team_a__"] = (
                        ko_df[TEAM_ROLE].eq(TEAM_A)
                    )
    
                    ko_df["__is_won__"] = (
                        ko_df["__stat1_lower__"]
                        .str.contains("won", na=False)
                    )
    
                    ko_df["__is_lost__"] = (
                        ko_df["__stat1_lower__"]
                        .str.contains("lost", na=False)
                    )
    
                    team_a_total = ko_df["__is_team_a__"].sum()
                    team_a_won = (
                        ko_df["__is_team_a__"]
                        & ko_df["__is_won__"]
                    ).sum()
                    team_a_lost = team_a_total - team_a_won
                    team_a_short = (
                        ko_df["__is_team_a__"]
                        & (pd.to_numeric(ko_df[cols["y"]], errors="coerce") >= 0)
                        & (pd.to_numeric(ko_df[cols["y"]], errors="coerce") <= 35)
                    ).sum()

                    team_a_long = team_a_total - team_a_short

                    team_a_long = (
                        ko_df["__is_team_a__"]
                        & ko_df[cols["stat2"]].astype(str).str.lower().eq("long")
                    ).sum()
                    team_a_retention = (
                        team_a_won / team_a_total
                        if team_a_total > 0 else 0
                    )
    
                    team_b_total = (~ko_df["__is_team_a__"]).sum()
    
                    team_b_won = (
                        (~ko_df["__is_team_a__"])
                        & ko_df["__is_lost__"]
                    ).sum()
    
                    team_b_lost = team_b_total - team_b_won
                    team_b_short = (
                        (~ko_df["__is_team_a__"])
                        & (pd.to_numeric(ko_df[cols["y"]], errors="coerce") >= 65)
                        & (pd.to_numeric(ko_df[cols["y"]], errors="coerce") <= 100)
                    ).sum()

                    team_b_long = team_b_total - team_b_short

                    team_b_long = (
                        (~ko_df["__is_team_a__"])
                        & ko_df[cols["stat2"]].astype(str).str.lower().eq("long")
                    ).sum()
                    team_b_retention = (
                        team_b_won / team_b_total
                        if team_b_total > 0 else 0
                    )
    
    
                    # Team B kickouts are recorded from the kicking team’s perspective
                    team_b_won = (
                        (~ko_df["__is_team_a__"])
                        & ko_df["__is_won__"]
                    ).sum()

                    team_b_lost = (
                        (~ko_df["__is_team_a__"])
                        & ko_df["__is_lost__"]
                    ).sum()

                    team_b_retention = (
                        team_b_won / team_b_total
                        if team_b_total > 0 else 0
                    )

                    y_vals = pd.to_numeric(ko_df[cols["y"]], errors="coerce")

                    short_zone_pct = (43.0 / 145.0) * 100.0
                    far_short_start = 100.0 - short_zone_pct

                    team_a_short_mask = (
                        ko_df["__is_team_a__"]
                        & (y_vals >= 0)
                        & (y_vals <= short_zone_pct)
                    )

                    team_a_long_mask = (
                        ko_df["__is_team_a__"]
                        & (y_vals > short_zone_pct)
                        & (y_vals <= 100)
                    )

                    team_b_short_mask = (
                        (~ko_df["__is_team_a__"])
                        & (y_vals >= far_short_start)
                        & (y_vals <= 100)
                    )

                    team_b_long_mask = (
                        (~ko_df["__is_team_a__"])
                        & (y_vals >= 0)
                        & (y_vals < far_short_start)
                    )

                    team_a_short = team_a_short_mask.sum()
                    team_a_long = team_a_long_mask.sum()
                    team_b_short = team_b_short_mask.sum()
                    team_b_long = team_b_long_mask.sum()

                    team_a_short_won = (
                        team_a_short_mask
                        & ko_df["__is_won__"]
                    ).sum()

                    team_a_long_won = (
                        team_a_long_mask
                        & ko_df["__is_won__"]
                    ).sum()

                    team_b_short_won = (
                        team_b_short_mask
                        & ko_df["__is_won__"]
                    ).sum()

                    team_b_long_won = (
                        team_b_long_mask
                        & ko_df["__is_won__"]
                    ).sum()

              
                    team_a_short_retention = (
                        team_a_short_won / team_a_short
                        if team_a_short > 0 else 0
                    )

                    team_b_short_retention = (
                        team_b_short_won / team_b_short
                        if team_b_short > 0 else 0
                    )

                    kickout_table = pd.DataFrame({
                        TEAM_A: [
                            team_a_total,
                            team_a_won,
                            team_a_lost,
                            f"{team_a_retention:.0%}",
                            f"{team_a_short_won} / {team_a_short} ({team_a_short_retention:.0%})"
                        ],
                        "Metric": [
                            "  Total",
                            "  Won",
                            "  Lost",
                            "  Retention",
                            "  Short Kickouts"
                        ],
                        TEAM_B: [
                            team_b_total,
                            team_b_won,
                            team_b_lost,
                            f"{team_b_retention:.0%}",
                            f"{team_b_short_won} / {team_b_short} ({team_b_short_retention:.0%})"
                        ]
                    })
                    if not show_short_kickouts:
                        kickout_table = kickout_table[
                            kickout_table["Metric"].str.strip() != "Short Kickouts"
                        ].copy()

                    st.markdown(
                        f"""
                        <div style="
                            display:flex;
                            justify-content:space-between;
                            font-weight:700;
                            font-size:13px;
                            margin-bottom:6px;
                            text-transform:uppercase;
                        ">
                            <span>{escape(dashboard_a)}</span>
                            <span>{escape(dashboard_b)}</span>
                        </div>
                        """,
                        unsafe_allow_html=True
                    )

                    for _, row in kickout_table.iterrows():
                        render_stat_bar(
                            TEAM_A,
                            TEAM_B,
                            row["Metric"].strip(),
                            row[TEAM_A],
                            row[TEAM_B]
                        )
                
                else:
                    st.info("No kickout data")
                    
                st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
    
                st.markdown(f"### {dashboard_a} Kickout Receivers")
    
                ko_receivers_df = dashboard_df.copy()
    
                ko_receivers_df = ko_receivers_df[
                    ko_receivers_df[TEAM_ROLE].eq(TEAM_A)
                ].copy()
    
                ko_receivers_df["__stat1_lower__"] = (
                    ko_receivers_df[cols["stat1"]]
                    .astype(str)
                    .str.lower()
                )
    
                ko_receivers_df = ko_receivers_df[
                    ko_receivers_df["__stat1_lower__"]
                    .str.contains("kick ?out", na=False)
                ].copy()
    
                ko_receivers_df = ko_receivers_df[
                    ko_receivers_df["__stat1_lower__"]
                    .str.contains("won", na=False)
                ].copy()
    
                if not ko_receivers_df.empty:
    
                    ko_receivers_df["__player_clean__"] = (
                        ko_receivers_df[cols["player"]]
                        .astype(str)
                        .apply(clean_player_name)
                    )
    
                    ko_receiver_table = (
                        ko_receivers_df
                        .groupby("__player_clean__")
                        .size()
                        .reset_index(name="Own KO Won")
                        .sort_values(
                            by="Own KO Won",
                            ascending=False
                        )
                        .head(8)
                    )
    
                    ko_receiver_table = ko_receiver_table.rename(
                        columns={
                            "__player_clean__": "Player"
                        }
                    )
    
                    st.dataframe(
                        ko_receiver_table,
                        hide_index=True,
                        use_container_width=True,
                        height=326
                    )


    st.markdown("---")
    st.markdown("### Match Events Timeline")

    timeline_col1 = st.container()
    
    with timeline_col1:
    
        st.markdown("#### First Half")
    
        fig_timeline_h1 = go.Figure()
    
        # --- First half scores ---
        h1_scores = timeline_df.copy()
    
        h1_scores = h1_scores[
            h1_scores[cols["half"]]
            .astype(str)
            .str.contains("1", na=False)
        ].copy()
    
        score_events = [
            "goal",
            "goal from penalty",
            "goal from free",
            "point",
            "point from free",
            "point from 45",
            "2 pointer",
            "2 pointer from free"
        ]
        
        h1_scores["__score_event__"] = (
            h1_scores[cols["stat1"]]
            .astype(str)
            .str.strip()
            .str.lower()
        )
        
        miss_events_timeline = [
            "wide",
            "wide from free",
            "short",
            "short from free",
            "off posts",
            "off posts from free",
            "off posts from 45",
            "saved",
            "saved from free",
            "saved out for 45",
            "out for 45",
            "out for 45 from free"
        ]
        
        h1_scores = h1_scores[
            h1_scores["__score_event__"].isin(score_events + miss_events_timeline)
        ]
    
        h1_scores["marker_colour"] = h1_scores["__score_event__"].map({
            "goal": "green",
            "goal from penalty": "green",
            "goal from free": "green",
            "2 pointer": "orange",
            "2 pointer from free": "orange",
            "point": "white",
            "point from free": "white",
            "point from 45": "white"
        })
    
   
        h1_score_only = h1_scores[
            h1_scores["__score_event__"].isin(score_events)
        ].copy()
        
        h1_miss_only = h1_scores[
            h1_scores["__score_event__"].isin(miss_events_timeline)
        ].copy()
        
        team_a_scores_h1 = h1_score_only[
            h1_score_only[TEAM_ROLE].eq(TEAM_A)
        ].copy()
        
        team_b_scores_h1 = h1_score_only[
            h1_score_only[TEAM_ROLE].eq(TEAM_B)
        ].copy()
        
        team_a_misses_h1 = h1_miss_only[
            h1_miss_only[TEAM_ROLE].eq(TEAM_A)
        ].copy()
        
        team_b_misses_h1 = h1_miss_only[
            h1_miss_only[TEAM_ROLE].eq(TEAM_B)
        ].copy()
        fig_timeline_h1.add_trace(
            go.Scatter(
                x=team_a_scores_h1["__minute__"],
                y=[1] * len(team_a_scores_h1),
                mode="markers",
                marker=dict(
                    size=9,
                    color=team_a_scores_h1["marker_colour"],
                    line=dict(color="#444444", width=1)
                ),
                name=f"{escape(dashboard_a)} Scores",
                hovertext=team_a_scores_h1[cols["player"]],
                hoverinfo="text"
            )
        )
        team_a_misses_h1["__miss_text__"] = (
            team_a_misses_h1["__score_event__"]
            .apply(lambda x: "$" if "short" in str(x).lower() else "")
        )

        h1_score_only = h1_scores[
            h1_scores["__score_event__"].isin(score_events)
        ].copy()
        
        h1_miss_only = h1_scores[
            h1_scores["__score_event__"].isin(miss_events_timeline)
        ].copy()
        
        team_a_scores_h1 = h1_score_only[
            h1_score_only[TEAM_ROLE].eq(TEAM_A)
        ].copy()
        
        team_b_scores_h1 = h1_score_only[
            h1_score_only[TEAM_ROLE].eq(TEAM_B)
        ].copy()
        
        team_a_misses_h1 = h1_miss_only[
            h1_miss_only[TEAM_ROLE].eq(TEAM_A)
        ].copy()
        
        team_b_misses_h1 = h1_miss_only[
            h1_miss_only[TEAM_ROLE].eq(TEAM_B)
        ].copy()

        team_a_misses_h1["__miss_text__"] = (
            team_a_misses_h1["__score_event__"]
            .apply(lambda x: "$" if "short" in str(x).lower() else "")
        )

        team_b_misses_h1["__miss_text__"] = (
            team_b_misses_h1["__score_event__"]
            .apply(lambda x: "$" if "short" in str(x).lower() else "")
        )

        fig_timeline_h1.add_trace(
            go.Scatter(
                x=team_a_misses_h1["__minute__"],
                y=[1] * len(team_a_misses_h1),
                mode="markers+text",
                text=team_a_misses_h1["__miss_text__"],
                textposition="middle center",
                textfont=dict(size=9, color="#888888"),
                marker=dict(
                    size=6,
                    color="#888888",
                    symbol=team_a_misses_h1["__score_event__"].apply(
                        lambda x: "circle-open" if "short" in str(x).lower() else "x-thin-open"
                    )
                ),
                name=f"{escape(dashboard_a)} Misses",
                hovertext=team_a_misses_h1[cols["stat1"]],
                hoverinfo="text"
            )
        )

        fig_timeline_h1.add_trace(
            go.Scatter(
                x=team_b_scores_h1["__minute__"],
                y=[2] * len(team_b_scores_h1),
                mode="markers",
                marker=dict(
                    size=9,
                    color=team_b_scores_h1["marker_colour"],
                    line=dict(color="#444444", width=1)
                ),
                name=f"{escape(dashboard_b)} Scores",
                hovertext=team_b_scores_h1[cols["player"]],
                hoverinfo="text"
            )
        )

        fig_timeline_h1.add_trace(
            go.Scatter(
                x=team_b_misses_h1["__minute__"],
                y=[2] * len(team_b_misses_h1),
                mode="markers+text",
                text=team_b_misses_h1["__miss_text__"],
                textposition="middle center",
                textfont=dict(size=9, color="#888888"),
                marker=dict(
                    size=6,
                    color="#888888",
                    symbol=team_b_misses_h1["__score_event__"].apply(
                        lambda x: "circle-open" if "short" in str(x).lower() else "x-thin-open"
                    )
                ),
                name=f"{escape(dashboard_b)} Misses",
                hovertext=team_b_misses_h1[cols["stat1"]],
                hoverinfo="text"
            )
        )
    # --- First half kickouts ---
    h1_kickouts = timeline_df.copy()

    h1_kickouts = h1_kickouts[
        h1_kickouts[cols["half"]]
        .astype(str)
        .str.contains("1", na=False)
    ].copy()

    h1_kickouts["__kickout_event__"] = (
        h1_kickouts[cols["stat1"]]
        .astype(str)
        .str.strip()
        .str.lower()
    )

    h1_kickouts = h1_kickouts[
        h1_kickouts["__kickout_event__"]
        .str.contains("kick ?out", na=False)
    ]
    h1_kickouts["kickout_symbol"] = (
    h1_kickouts["__kickout_event__"]
    .apply(
        lambda x:
        "triangle-up" if "won" in x
        else "triangle-down"
    )
    )    

    team_a_kickouts_h1 = h1_kickouts[
        h1_kickouts[TEAM_ROLE].eq(TEAM_A)
    ]

    team_b_kickouts_h1 = h1_kickouts[
        h1_kickouts[TEAM_ROLE].eq(TEAM_B)
    ]

    fig_timeline_h1.add_trace(
        go.Scatter(
            x=team_a_kickouts_h1["__minute__"],
            y=[3] * len(team_a_kickouts_h1),
            mode="markers",
            marker=dict(
                size=9,
                color="blue",
                symbol=team_a_kickouts_h1["kickout_symbol"],
                line=dict(color="#444444", width=1)
            ),
            name=f"{escape(dashboard_a)} Kickouts",
            hovertext=team_a_kickouts_h1[cols["stat1"]],
            hoverinfo="text"
        )
    )

    fig_timeline_h1.add_trace(
        go.Scatter(
            x=team_b_kickouts_h1["__minute__"],
            y=[4] * len(team_b_kickouts_h1),
            mode="markers",
            marker=dict(
                size=9,
                color="purple",
                symbol=team_b_kickouts_h1["kickout_symbol"],
                line=dict(color="#444444", width=1)
            ),
            name=f"{escape(dashboard_b)} Kickouts",
            hovertext=team_b_kickouts_h1[cols["stat1"]],
            hoverinfo="text"
        )
    )
    # --- First half turnovers from Team A perspective ---
    h1_turnovers = timeline_df.copy()

    h1_turnovers = h1_turnovers[
        h1_turnovers[cols["half"]]
        .astype(str)
        .str.contains("1", na=False)
    ].copy()

    h1_turnovers["__turnover_event__"] = (
        h1_turnovers[cols["stat1"]]
        .astype(str)
        .str.strip()
        .str.lower()
    )

    h1_turnovers = h1_turnovers[
        h1_turnovers["__turnover_event__"].isin([
            "turnover won",
            "turnover lost"
        ])
    ]

    h1_turnovers["turnover_colour"] = (
        h1_turnovers["__turnover_event__"]
        .apply(
            lambda x:
            "green" if x == "turnover won"
            else "red"
        )
    )
     
    fig_timeline_h1.add_trace(
        go.Scatter(
            x=h1_turnovers["__minute__"],
            y=[5] * len(h1_turnovers),
            mode="markers",
            marker=dict(
                size=9,
                color=h1_turnovers["turnover_colour"],
                symbol="circle",
                line=dict(color="#444444", width=1)
            ),
            name="Turnovers",
            hovertext=h1_turnovers[cols["stat1"]],
            hoverinfo="text"
        )
    )
    fig_timeline_h1.update_layout(
        height=420,
        paper_bgcolor="#F2F2F2",
        plot_bgcolor="#F2F2F2",
        margin=dict(l=40, r=20, t=20, b=40),

        xaxis=dict(
            tickmode="linear",
            tick0=0,
            dtick=5,
            ticks="outside",
            ticklen=8,
            minor_ticks="outside",
            title="Minutes"
        ),
    
        yaxis=dict(
            tickmode="array",
            tickvals=[1, 2, 3, 4, 5],
            ticktext=[
                f"{escape(dashboard_a)} Scores",
                f"{escape(dashboard_b)} Scores",
                f"{escape(dashboard_a)} Kickouts",
                f"{escape(dashboard_b)} Kickouts",
                "Turnovers"
            ],
            range=[0.5, 5.5]
        ),
        showlegend=False
    )

    st.plotly_chart(
        fig_timeline_h1,
        use_container_width=True,
        key="timeline_first_half"
    )
    with st.container():

            st.markdown("#### Second Half")
    
            fig_timeline_h2 = go.Figure()
            
            # --- Second half scores ---
            h2_scores = timeline_df.copy()
            
            h2_scores = h2_scores[
                h2_scores[cols["half"]]
                .astype(str)
                .str.contains("2", na=False)
            ].copy()
            
            score_events = [
                "goal",
                "goal from penalty",
                "goal from free",
                "point",
                "point from free",
                "point from 45",
                "2 pointer",
                "2 pointer from free"
            ]
            
            h2_scores["__score_event__"] = (
                h2_scores[cols["stat1"]]
                .astype(str)
                .str.strip()
                .str.lower()
            )
            
            h2_scores = h2_scores[
                h2_scores["__score_event__"].isin(score_events + miss_events_timeline)
            ]
            
            h2_scores["marker_colour"] = h2_scores["__score_event__"].map({
                "goal": "green",
                "goal from penalty": "green",
                "goal from free": "green",
                "2 pointer": "orange",
                "2 pointer from free": "orange",
                "point": "white",
                "point from free": "white",
                "point from 45": "white"
            })
            
            h2_score_only = h2_scores[
                h2_scores["__score_event__"].isin(score_events)
            ].copy()
            
            h2_score_only = h2_scores[
                h2_scores["__score_event__"].isin(score_events)
            ].copy()
            
            h2_miss_only = h2_scores[
                h2_scores["__score_event__"].isin(miss_events_timeline)
            ].copy()
            
            team_a_scores_h2 = h2_score_only[
                h2_score_only[TEAM_ROLE].eq(TEAM_A)
            ].copy()
            
            team_b_scores_h2 = h2_score_only[
                h2_score_only[TEAM_ROLE].eq(TEAM_B)
            ].copy()
            
            team_a_misses_h2 = h2_miss_only[
                h2_miss_only[TEAM_ROLE].eq(TEAM_A)
            ].copy()
            
            team_b_misses_h2 = h2_miss_only[
                h2_miss_only[TEAM_ROLE].eq(TEAM_B)
            ].copy()
            fig_timeline_h2.add_trace(
                go.Scatter(
                    x=team_a_scores_h2["__minute__"],
                    y=[1] * len(team_a_scores_h2),
                    mode="markers",
                    marker=dict(
                        size=9,
                        color=team_a_scores_h2["marker_colour"],
                        line=dict(color="#444444", width=1)
                    ),
                    name=f"{escape(dashboard_a)} Scores",
                    hovertext=team_a_scores_h2[cols["player"]],
                    hoverinfo="text"
                )
            )
            team_a_misses_h2["__miss_text__"] = (
                team_a_misses_h2["__score_event__"]
                .apply(lambda x: "$" if "short" in str(x).lower() else "")
            )

            team_b_misses_h2["__miss_text__"] = (
                team_b_misses_h2["__score_event__"]
                .apply(lambda x: "$" if "short" in str(x).lower() else "")
            )

            fig_timeline_h2.add_trace(
                go.Scatter(
                    x=team_a_misses_h2["__minute__"],
                    y=[1] * len(team_a_misses_h2),
                    mode="markers+text",
                    text=team_a_misses_h2["__miss_text__"],
                    textposition="middle center",
                    textfont=dict(size=9, color="#888888"),
                    marker=dict(
                        size=6,
                        color="#888888",
                        symbol=team_a_misses_h2["__score_event__"].apply(
                            lambda x: "circle-open" if "short" in str(x).lower() else "x-thin-open"
                        )
                    ),
                    name=f"{escape(dashboard_a)} Misses",
                    hovertext=team_a_misses_h2[cols["stat1"]],
                    hoverinfo="text"
                )
            )

            fig_timeline_h2.add_trace(
                go.Scatter(
                    x=team_b_scores_h2["__minute__"],
                    y=[2] * len(team_b_scores_h2),
                    mode="markers",
                    marker=dict(
                        size=9,
                        color=team_b_scores_h2["marker_colour"],
                        line=dict(color="#444444", width=1)
                    ),
                    name=f"{escape(dashboard_b)} Scores",
                    hovertext=team_b_scores_h2[cols["player"]],
                    hoverinfo="text"
                )
            )

            fig_timeline_h2.add_trace(
                go.Scatter(
                    x=team_b_misses_h2["__minute__"],
                    y=[2] * len(team_b_misses_h2),
                    mode="markers+text",
                    text=team_b_misses_h2["__miss_text__"],
                    textposition="middle center",
                    textfont=dict(size=9, color="#888888"),
                    marker=dict(
                        size=6,
                        color="#888888",
                        symbol=team_b_misses_h2["__score_event__"].apply(
                            lambda x: "circle-open" if "short" in str(x).lower() else "x-thin-open"
                        )
                    ),
                    name=f"{escape(dashboard_b)} Misses",
                    hovertext=team_b_misses_h2[cols["stat1"]],
                    hoverinfo="text"
                )
            )
            
            # --- Second half kickouts ---
            h2_kickouts = timeline_df.copy()

            h2_kickouts = h2_kickouts[
                h2_kickouts[cols["half"]]
                .astype(str)
                .str.contains("2", na=False)
            ].copy()

            h2_kickouts["__kickout_event__"] = (
                h2_kickouts[cols["stat1"]]
                .astype(str)
                .str.strip()
                .str.lower()
            )

            h2_kickouts = h2_kickouts[
                h2_kickouts["__kickout_event__"]
                .str.contains("kick ?out", na=False)
            ]

            h2_kickouts["kickout_symbol"] = (
                h2_kickouts["__kickout_event__"]
                .apply(
                    lambda x:
                    "triangle-up" if "won" in x
                    else "triangle-down"
                )
            )

            team_a_kickouts_h2 = h2_kickouts[
                h2_kickouts[TEAM_ROLE].eq(TEAM_A)
            ]

            team_b_kickouts_h2 = h2_kickouts[
                h2_kickouts[TEAM_ROLE].eq(TEAM_B)
            ]

            fig_timeline_h2.add_trace(
                go.Scatter(
                    x=team_a_kickouts_h2["__minute__"],
                    y=[3] * len(team_a_kickouts_h2),
                    mode="markers",
                    marker=dict(
                        size=9,
                        color="blue",
                        symbol=team_a_kickouts_h2["kickout_symbol"],
                        line=dict(color="#444444", width=1)
                    ),
                    name=f"{escape(dashboard_a)} Kickouts",
                    hovertext=team_a_kickouts_h2[cols["stat1"]],
                    hoverinfo="text"
                )
            )

            fig_timeline_h2.add_trace(
                go.Scatter(
                    x=team_b_kickouts_h2["__minute__"],
                    y=[4] * len(team_b_kickouts_h2),
                    mode="markers",
                    marker=dict(
                        size=9,
                        color="purple",
                        symbol=team_b_kickouts_h2["kickout_symbol"],
                        line=dict(color="#444444", width=1)
                    ),
                    name=f"{escape(dashboard_b)} Kickouts",
                    hovertext=team_b_kickouts_h2[cols["stat1"]],
                    hoverinfo="text"
                )
            )

            # --- Second half turnovers from Team A perspective ---
            h2_turnovers = timeline_df.copy()

            h2_turnovers = h2_turnovers[
                h2_turnovers[cols["half"]]
                .astype(str)
                .str.contains("2", na=False)
            ].copy()

            h2_turnovers["__turnover_event__"] = (
                h2_turnovers[cols["stat1"]]
                .astype(str)
                .str.strip()
                .str.lower()
            )

            h2_turnovers = h2_turnovers[
                h2_turnovers["__turnover_event__"].isin([
                    "turnover won",
                    "turnover lost"
                ])
            ]

            h2_turnovers["turnover_colour"] = (
                h2_turnovers["__turnover_event__"]
                .apply(
                    lambda x:
                    "green" if x == "turnover won"
                    else "red"
                )
            )

            fig_timeline_h2.add_trace(
                go.Scatter(
                    x=h2_turnovers["__minute__"],
                    y=[5] * len(h2_turnovers),
                    mode="markers",
                    marker=dict(
                        size=9,
                        color=h2_turnovers["turnover_colour"],
                        symbol="circle",
                        line=dict(color="#444444", width=1)
                    ),
                    name="Turnovers",
                    hovertext=h2_turnovers[cols["stat1"]],
                    hoverinfo="text"
                )
            )

            fig_timeline_h2.update_layout(
                height=420,
                paper_bgcolor="#F2F2F2",
                plot_bgcolor="#F2F2F2",
                margin=dict(l=40, r=20, t=20, b=40),
                xaxis=dict(
                    tickmode="linear",
                    tick0=0,
                    dtick=5,
                    title="Minutes"
                ),
                yaxis=dict(
                    tickmode="array",
                    tickvals=[1, 2, 3, 4, 5],
                    ticktext=[
                        f"{escape(dashboard_a)} Scores",
                        f"{escape(dashboard_b)} Scores",
                        f"{escape(dashboard_a)} Kickouts",
                        f"{escape(dashboard_b)} Kickouts",
                        "Turnovers"
                    ],
                    range=[0.5, 5.5]
                ),
                
                showlegend=False
            )

            st.plotly_chart(
                fig_timeline_h2,
                use_container_width=True,
                key="timeline_second_half"
            )
        
            st.markdown(
                "<div style='height:80px;'></div>",
                unsafe_allow_html=True
            )

with tab1:
    fig = make_pitch_figure(goal_names=(analysis_a, analysis_b) if len(filtered_matches) == 1 else (None, None))

    marker_df = plot_df.copy()

    if len(marker_df):
        marker_df["__x_plot_flipped__"] = (
            100
            - marker_df["__x_plot__"]
        )

        marker_df["__y_plot_flipped__"] = (
            100
            - marker_df["__y_plot__"]
        )
        add_numbered_markers(
            fig,
            marker_df,
            "__x_plot_flipped__",
            "__y_plot_flipped__",
            "__plot_number__",
            cols["outcome"],
            cols["player"]
        )

    with st.expander(
        "Player Shot Analysis Table",
        expanded=False
    ):
        shot_table_df = analysis_df.copy()

        shot_table_df = shot_table_df[
            shot_table_df[TEAM_ROLE].eq(TEAM_A)
        ].copy()

        shot_table_df["__player_clean__"] = (
            shot_table_df[cols["player"]]
            .astype(str)
            .apply(clean_player_name)
        )

        shot_table_df["__stat1_lower__"] = (
            shot_table_df[cols["stat1"]]
            .astype(str)
            .str.strip()
            .str.lower()
        )

        shot_table_events = [
            "goal",
            "goal from penalty",
            "goal from free",
            "point",
            "point from free",
            "point from 45",
            "2 pointer",
            "2 pointer from free",
            "wide",
            "wide from free",
            "short",
            "short from free",
            "saved",
            "saved from free",
            "saved out for 45",
            "off posts",
            "off posts from free",
            "out for 45",
            "out for 45 from free"
        ]

        shot_table_df = shot_table_df[
            shot_table_df["__stat1_lower__"].isin(
                shot_table_events
            )
        ].copy()

        shot_table_df["__is_placed__"] = (
            shot_table_df[cols["stat2"]]
            .fillna("")
            .astype(str)
            .str.strip() != ""
        )

        def build_player_shot_summary(df):

            if df.empty:
                return pd.DataFrame()

            summary = (
                df.groupby("__player_clean__")
                .agg(
                    Goals=(
                        "__stat1_lower__",
                        lambda x: x.isin([
                            "goal",
                            "goal from penalty",
                            "goal from free"
                        ]).sum()
                    ),
                    TwoPointers=(
                        "__stat1_lower__",
                        lambda x: x.isin([
                            "2 pointer",
                            "2 pointer from free"
                        ]).sum()
                    ),
                    Points=(
                        "__stat1_lower__",
                        lambda x: x.isin([
                            "point",
                            "point from free",
                            "point from 45"
                        ]).sum()
                    ),
                    Wides=(
                        "__stat1_lower__",
                        lambda x: x.str.contains(
                            "wide",
                            na=False
                        ).sum()
                    ),
                    Shorts=(
                        "__stat1_lower__",
                        lambda x: x.str.contains(
                            "short",
                            na=False
                        ).sum()
                    ),
                    Saved=(
                        "__stat1_lower__",
                        lambda x: x.isin([
                            "saved",
                            "saved from free",
                            "saved out for 45"
                        ]).sum()
                    ),
                    OffPosts=(
                        "__stat1_lower__",
                        lambda x: x.str.contains(
                            "off posts",
                            na=False
                        ).sum()
                    ),
                    OutFor45=(
                        "__stat1_lower__",
                        lambda x: x.isin([
                            "out for 45",
                            "out for 45 from free"
                        ]).sum()
                    ),
                    TotalShots=(
                        "__stat1_lower__",
                        "count"
                    )
                )
                .reset_index()
            )

            summary["Scores"] = (
                summary["Goals"]
                + summary["TwoPointers"]
                + summary["Points"]
            )

            summary["Efficiency"] = (
                summary["Scores"]
                / summary["TotalShots"]
            ).fillna(0)

            summary["Efficiency"] = (
                (
                    summary["Efficiency"]
                    * 100
                )
                .round(0)
                .astype(int)
                .astype(str)
                + "%"
            )

            summary["Score Return"] = (
                summary["Goals"]
                .astype(str)
                + "-"
                + (
                    summary["Points"]
                    + (
                        summary["TwoPointers"]
                        * 2
                    )
                ).astype(str)
            )

            summary = summary.rename(
                columns={
                    "__player_clean__": "Player",
                    "TwoPointers": "2 Pointers",
                    "OffPosts": "Off Posts",
                    "OutFor45": "Out for 45",
                    "TotalShots": "Total Shots"
                }
            )

            summary = summary[
                [
                    "Player",
                    "Goals",
                    "2 Pointers",
                    "Points",
                    "Efficiency",
                    "Score Return",
                    "Wides",
                    "Shorts",
                    "Saved",
                    "Off Posts",
                    "Out for 45",
                    "Total Shots"
                ]
            ].sort_values(
                by="Total Shots",
                ascending=False
            )

            return summary

        play_table = (
            build_player_shot_summary(
                shot_table_df[
                    ~shot_table_df[
                        "__is_placed__"
                    ]
                ]
            )
        )

        placed_table = (
            build_player_shot_summary(
                shot_table_df[
                    shot_table_df[
                        "__is_placed__"
                    ]
                ]
            )
        )
        def hide_all_zero_columns(table):
            if table.empty:
                return table

            always_show = [
                "Player",
                "Efficiency",
                "Score Return",
                "Total Shots"
            ]

            columns_to_keep = []

            for column in table.columns:
                if column in always_show:
                    columns_to_keep.append(column)
                elif pd.api.types.is_numeric_dtype(table[column]):
                    if table[column].fillna(0).ne(0).any():
                        columns_to_keep.append(column)
                else:
                    columns_to_keep.append(column)

            return table[columns_to_keep]

        play_table = hide_all_zero_columns(
            play_table
        )

        placed_table = hide_all_zero_columns(
            placed_table
        )
        st.markdown(
            "**Shots From Play**"
        )

        st.dataframe(
            play_table,
            use_container_width=True,
            hide_index=True
        )

        st.markdown(
            "**Placed Ball Shots**"
        )

        st.dataframe(
            placed_table,
            use_container_width=True,
            hide_index=True
        )

    col1, col2 = st.columns(
        [2, 5],
        vertical_alignment="top"
    )
    
    with col1:
        show_legend = st.checkbox(
            "Show Legend",
            value=True,
            key="show_pitch_legend"
        )
        show_player_names = st.checkbox(
            "Show Player Names",
            value=False,
            key="show_player_names"
        )

        if show_legend:
            st.markdown("### Legend")

            if mode == "Shots":
                st.markdown(
                    """
                    <div style="
                        font-size:12px;
                        margin-bottom:8px;
                        line-height:1.3;
                    ">
                        ⚪ White border = From Play<br>
                        ⚫ Black border = From Placed
                    </div>
                    """,
                    unsafe_allow_html=True
                )

            legend_counts = (
                marker_df[cols["outcome"]]
                .map(normalize_outcome)
                .value_counts()
                .reset_index()
            )

            legend_counts.columns = ["category", "count"]

            palette = event_palette_all() if st.session_state.get("mode") == "All events" else event_palette()

            for _, row in legend_counts.iterrows():
                cat = row["category"]
                cnt = row["count"]

                if str(cat).lower() == "point":
                    color = "#FFFFFF"
                    border_color = "#444444"
                elif str(cat).lower() == "2 pointer":
                    color = "#FFA500"
                    border_color = "#444444"
                else:
                    color = palette.get(cat, "#000000")
                    border_color = "#E8E8E8"

                st.markdown(
                    f"""
                    <div style="display:flex; align-items:center; margin-bottom:6px;">
                        <div style="
                            width:14px;
                            height:14px;
                            border-radius:50%;
                            background:{color};
                            border:2px solid {border_color};
                            margin-right:8px;
                            flex-shrink:0;
                        "></div>
                        <div style="font-size:14px;">{cat} ({cnt})</div>
                    </div>
                    """,
                    unsafe_allow_html=True
                )

    # --- Channel breakdown (1 = left, 3 = right) ---
        st.markdown("<h4 style='margin-bottom:4px;'>Channel breakdown</h4>", unsafe_allow_html=True)

        channel_df = plot_df.copy()

        # Only keep plotted points
        channel_df = channel_df[
            (channel_df["__x_plot__"].notna()) & (channel_df["__y_plot__"].notna())
        ]

        # Use original % positions for clean split
        x_series = channel_df[cols["x"]]


        channel_df["Channel"] = pd.cut(
            x_series,
            bins=[-0.01, 33.33, 66.66, 100.01],
            labels=["1", "2", "3"]
        )

        channel_df["Outcome"] = channel_df[cols["outcome"]].map(normalize_outcome)

        channel_table = (
            channel_df.groupby(["Outcome", "Channel"])
            .size()
            .unstack(fill_value=0)
            .reset_index()
        )
        # Swap Channel 1 and Channel 3 counts to match the flipped pitch map
        if "1" in channel_table.columns and "3" in channel_table.columns:
            channel_table[["1", "3"]] = channel_table[["3", "1"]]

        # Add totals row
        totals = channel_table.select_dtypes(include='number').sum()
        totals["Outcome"] = "Total"

        channel_table = pd.concat(
            [channel_table, pd.DataFrame([totals])],
            ignore_index=True
        )
        st.markdown("""
        <style>
        /* Center align headers */
        div[data-testid="stDataFrame"] [role="columnheader"] div {
            justify-content: center !important;
            text-align: center !important;
        }

        /* Center align values */
        div[data-testid="stDataFrame"] [role="gridcell"] div {
            justify-content: center !important;
            text-align: center !important;
        }
        /* Reduce row height */
        div[data-testid="stDataFrame"] [role="gridcell"] {
            min-height: 24px !important;
            height: 24px !important;
        }
        
        /* Reduce header height */
        div[data-testid="stDataFrame"] [role="columnheader"] {
            min-height: 24px !important;
            height: 24px !important;
        }
        </style>
        """, unsafe_allow_html=True)
        
        st.markdown(
            """
            <style>
            table {
                width: auto !important;
            }
    
            table th,
            table td {
                padding: 4px 8px !important;
                white-space: nowrap !important;
            }
    
            table th:first-child,
            table td:first-child {
                width: 75px !important;
                max-width: 75px !important;
            }
    
            table th:not(:first-child),
            table td:not(:first-child) {
                width: 42px !important;
                max-width: 42px !important;
                text-align: center !important;
            }
            </style>
            """,
            unsafe_allow_html=True
        )
        
        st.table(
        channel_table.style.apply(
            lambda row: [
                "font-weight: bold" if row["Outcome"] == "Total" else ""
                for _ in row
            ],
            axis=1
        )
    )

    with col2:
        st.plotly_chart(fig, use_container_width=False)

    #st.markdown(
        #"<div style='text-align:right; font-size:12px; color:grey;'>Note: Events with x/y = -1 were not plotted on the pitch.</div>",
        #unsafe_allow_html=True
    #)


with tab2:


   
    def is_in(event_series, values):
        return event_series.isin(values)

    st.subheader("Shots / Scores / Misses by Match")

    miss_events = [
        "wide", "wide from free", "short", "out for 45", "saved",
        "short from free", "wide from 45", "off posts from 45", "short from 45", "saved out for 45", "off posts"
    ]

    score_events = [
        "point", "point from free", "2 pointer", "point from 45",
        "2 pointer from free", "goal", "goal from penalty",
        "goal from free"
    ]

    scoring_df = plot_df.copy()

    scoring_df = scoring_df[scoring_df[TEAM_ROLE].isin([TEAM_A, TEAM_B])].copy()
    scoring_df["__team_group__"] = scoring_df[TEAM_ROLE]

    scoring_event_series = scoring_df[cols["stat1"]].astype(str).str.lower()
    score_mask = scoring_event_series.isin(score_events)
    miss_mask = scoring_event_series.isin(miss_events)
    shot_mask = score_mask | miss_mask

    scoring_df = scoring_df[shot_mask].copy()
    scoring_df["__is_score__"] = scoring_df[cols["stat1"]].astype(str).str.lower().isin(score_events)
    scoring_df["__is_miss__"] = scoring_df[cols["stat1"]].astype(str).str.lower().isin(miss_events)

    overall_summary = (
        scoring_df.groupby("__team_group__")
        .agg(
            Shots=("__team_group__", "size"),
            Scores=("__is_score__", "sum"),
            Misses=("__is_miss__", "sum")
        )
        .reset_index()
    )

    if not overall_summary.empty:
        overall_summary["Efficiency"] = overall_summary["Scores"] / overall_summary["Shots"]
        y_max = overall_summary[["Shots", "Scores", "Misses"]].max().max()
    else:
        overall_summary["Efficiency"] = pd.Series(dtype=float)
        y_max = 1

    has_team_a = (overall_summary["__team_group__"] == TEAM_A).any()
    has_team_b = (overall_summary["__team_group__"] == TEAM_B).any()

    col1, col2 = st.columns(2)

    if not has_team_a and not has_team_b:
        st.info("No scoring data available for the current filters.")

    with col1:
        if has_team_a:
            team_a_summary = overall_summary[
                overall_summary["__team_group__"] == TEAM_A
            ].melt(
                id_vars="__team_group__",
                value_vars=["Shots", "Scores", "Misses"],
                var_name="Metric",
                value_name="Count"
            )

            fig_ball = px.bar(
                team_a_summary,
                x="Metric",
                y="Count",
                text="Count",
                title=f"{escape(analysis_a)} Scoring Summary",
                color="Metric",
                color_discrete_map={
                    "Shots": "#1f77b4",
                    "Scores": "#90EE90",
                    "Misses": "#FF3B30"
                }
            )

            ball_eff = overall_summary.loc[
                overall_summary["__team_group__"] == TEAM_A, "Efficiency"
            ].iloc[0]

            fig_ball.add_annotation(
                x=0.5,
                y=1.12,
                xref="paper",
                yref="paper",
                text=f"Efficiency: {ball_eff:.0%}",
                showarrow=False,
                font=dict(size=16)
            )

            fig_ball.update_layout(
                paper_bgcolor="rgba(0,0,0,0)",
                shapes=[
                    dict(
                        type="rect",
                        xref="paper", yref="paper",
                        x0=0, y0=0, x1=1, y1=1,
                        line=dict(color="#FF7F7F", width=2)
                    )
                ],
                margin=dict(t=60),
                yaxis=dict(range=[0, y_max]),
                showlegend=False
            )

            st.plotly_chart(fig_ball, use_container_width=True)

    with col2:
        if has_team_b:
            team_b_summary = overall_summary[
                overall_summary["__team_group__"] == TEAM_B
            ].melt(
                id_vars="__team_group__",
                value_vars=["Shots", "Scores", "Misses"],
                var_name="Metric",
                value_name="Count"
            )

            fig_opp = px.bar(
                team_b_summary,
                x="Metric",
                y="Count",
                text="Count",
                title=f"{escape(analysis_b)} Scoring Summary",
                color="Metric",
                color_discrete_map={
                    "Shots": "#1f77b4",
                    "Scores": "#90EE90",
                    "Misses": "#FF3B30"
                }
            )

            team_b_eff = overall_summary.loc[
                overall_summary["__team_group__"] == TEAM_B, "Efficiency"
            ].iloc[0]

            fig_opp.add_annotation(
                x=0.5,
                y=1.12,
                xref="paper",
                yref="paper",
                text=f"Efficiency: {team_b_eff:.0%}",
                showarrow=False,
                font=dict(size=16)
            )

            fig_opp.update_layout(
                paper_bgcolor="rgba(0,0,0,0)",
                shapes=[
                    dict(
                        type="rect",
                        xref="paper", yref="paper",
                        x0=0, y0=0, x1=1, y1=1,
                        line=dict(color="#333333", width=2)
                    )
                ],
                margin=dict(t=60),
                yaxis=dict(range=[0, y_max]),
                showlegend=False
            )

            st.plotly_chart(fig_opp, use_container_width=True)

    event_series = plot_df[cols["stat1"]].astype(str).str.lower()

    count_misses = is_in(event_series, miss_events).sum()
    count_scores = is_in(event_series, score_events).sum()
    count_score_attempts = count_misses + count_scores
    shot_efficiency = count_scores / count_score_attempts if count_score_attempts else 0

    miss_events_from_frees = [
        "wide from free", "short from free", "out for 45 from free",
        "saved from free", "wide from 45", "short from 45", "off posts from free"
    ]

    score_events_from_frees = [
        "point from free", "point from 45", "2 pointer from free", "goal from free"
    ]

    count_misses_from_frees = is_in(event_series, miss_events_from_frees).sum()
    count_scores_from_frees = is_in(event_series, score_events_from_frees).sum()
    count_attempts_from_frees = count_misses_from_frees + count_scores_from_frees
    count_misses_from_play = count_misses - count_misses_from_frees
    count_scores_from_play = count_scores - count_scores_from_frees
    count_attempts_from_play = count_misses_from_play + count_scores_from_play

    shot_efficiency_from_play = (
        count_scores_from_play / count_attempts_from_play
        if count_attempts_from_play else 0
    )

    shot_efficiency_from_frees = (
        count_scores_from_frees / count_attempts_from_frees
        if count_attempts_from_frees else 0
    )

    if cols["match_no"] and cols["stat1"] and cols["team"]:
        shot_df = plot_df.copy()
        shot_df = shot_df[shot_df[TEAM_ROLE].eq(TEAM_A)]

        event_series = shot_df[cols["stat1"]].astype(str).str.lower()

        miss_mask = is_in(event_series, miss_events)
        score_mask = is_in(event_series, score_events)
        shot_mask = miss_mask | score_mask

        shot_df = shot_df[shot_mask].copy()
        shot_df["measure"] = "Shots"

        scores_df = shot_df[
            is_in(shot_df[cols["stat1"]].astype(str).str.lower(), score_events)
        ].copy()
        scores_df["measure"] = "Scores"

        misses_df = shot_df[
            is_in(shot_df[cols["stat1"]].astype(str).str.lower(), miss_events)
        ].copy()
        misses_df["measure"] = "Misses"

        summary_df = pd.concat([shot_df, scores_df, misses_df], ignore_index=True)

        summary = (
            summary_df.groupby([cols["match_no"], "measure"])
            .size()
            .reset_index(name="count")
        )

        summary = sort_match_rows(summary)
        efficiency_summary = (
            summary.pivot(index=cols["match_no"], columns="measure", values="count")
            .fillna(0)
            .reset_index()
        )

        efficiency_summary = sort_match_rows(efficiency_summary)
        if "Scores" not in efficiency_summary.columns:
            efficiency_summary["Scores"] = 0
        if "Shots" not in efficiency_summary.columns:
            efficiency_summary["Shots"] = 0

        efficiency_summary["Shot Efficiency"] = (
            efficiency_summary["Scores"] / efficiency_summary["Shots"].replace(0, pd.NA)
        ).fillna(0)

        summary["match_label"] = summary[cols["match_no"]].astype(str).map(
            lambda x: next((label for label, num in match_labels.items() if num == x), x)
        )

        fig_summary = px.bar(
            summary,
            x="match_label",
            y="count",
            text="count",
            color="measure",
            barmode="group",
            category_orders={"measure": ["Shots", "Scores", "Misses"]},
            title=f"{escape(analysis_a)} Shots, Scores and Misses per Match",
            color_discrete_map={
                "Shots": "#1f77b4",
                "Scores": "#90EE90",
                "Misses": "#FF3B30"
            }
        )

        fig_summary.update_xaxes(
            categoryorder="array",
            categoryarray=summary["match_label"].unique()
        )

        efficiency_summary["match_label"] = efficiency_summary[cols["match_no"]].astype(str).map(
            lambda x: next((label for label, num in match_labels.items() if str(num) == x), x)
        )

        if not summary.empty:
            fig_summary.add_scatter(
                x=efficiency_summary["match_label"],
                y=efficiency_summary["Shot Efficiency"] * summary["count"].max(),
                mode="lines+markers+text",
                text=[f"{round(v * 100)}%" for v in efficiency_summary["Shot Efficiency"]],
                textposition="top center",
                name="Shot Efficiency",
                showlegend=False
            )

        fig_summary.update_layout(xaxis_tickangle=-45)
        st.plotly_chart(fig_summary, use_container_width=True)

        player_summary_display = build_player_scoring_table(
            plot_df=plot_df,
            cols=cols,
            score_events=score_events,
            miss_events=miss_events,
        )

    if player_summary_display is not None and not player_summary_display.empty:
        st.markdown("### Player scoring breakdown")
    
        scoring_heatmap_df = player_summary_display.copy()
    
        heatmap_cols = [
            c for c in scoring_heatmap_df.columns
            if c not in ["Player", "Shot Efficiency"]
        ]
    
        fig_score_heat = px.imshow(
            scoring_heatmap_df[heatmap_cols]
            .div(
                scoring_heatmap_df[heatmap_cols]
                .max(axis=0)
                .replace(0, 1),
                axis=1
            )
            .T,
            x=scoring_heatmap_df["Player"],
            y=heatmap_cols,
            text_auto=False,
            aspect="auto",
            title="Player Scoring Activity"
        )
    
        fig_score_heat.update_traces(
            text=scoring_heatmap_df[heatmap_cols].T,
            texttemplate="%{text}",
            hovertemplate=(
                "Player=%{x}"
                "<br>Metric=%{y}"
                "<br>Value=%{text}"
                "<extra></extra>"
            )
        )
    
        fig_score_heat.update_layout(
            height=420,
            xaxis_title=None,
            yaxis_title="Metric",
            margin=dict(l=80, r=65, t=40, b=15)
        )
    
        st.plotly_chart(
            fig_score_heat,
            use_container_width=True
        )
    
        # --- Shot efficiency values aligned to heatmap order ---
        shot_efficiency_values = []
    
        for _, row in scoring_heatmap_df.iterrows():
            shots = row.get("Shots", 0)
            scores = row.get("Scores", 0)
    
            if shots > 0:
                shot_efficiency_values.append(
                    f"{round((scores / shots) * 100)}%"
                )
            else:
                shot_efficiency_values.append("-")
    
        # --- Shot efficiency row aligned to heatmap ---
        fig_efficiency = go.Figure()
    
        fig_efficiency.add_trace(
            go.Scatter(
                x=scoring_heatmap_df["Player"],
                y=[0] * len(scoring_heatmap_df),
                mode="text",
                text=shot_efficiency_values,
                textfont=dict(size=14, color="black"),
                hoverinfo="skip"
            )
        )
    
        fig_efficiency.add_annotation(
            x=-0.02,
            y=0.5,
            xref="paper",
            yref="paper",
            text="<b>Shot Efficiency</b>",
            showarrow=False,
            xanchor="right",
            yanchor="middle",
            font=dict(size=13, color="black")
        )
    
        fig_efficiency.update_layout(
            height=35,
            margin=dict(l=85, r=65, t=0, b=0),
            paper_bgcolor="white",
            plot_bgcolor="white",
            showlegend=False
        )
    
        fig_efficiency.update_xaxes(
            visible=False,
            categoryorder="array",
            categoryarray=scoring_heatmap_df["Player"]
        )
    
        fig_efficiency.update_yaxes(
            visible=False,
            range=[-0.5, 0.5]
        )
    
        st.plotly_chart(
            fig_efficiency,
            use_container_width=True,
            config={"displayModeBar": False}
        )
    
        st.dataframe(
            player_summary_display,
            use_container_width=True
        )
        st.markdown(
            "<div style='height:80px;'></div>",
            unsafe_allow_html=True
        )
    
    else:
        st.info("No player scoring data for current filters.")
    
    with tab3:
        st.markdown("### Kickout Analysis")
    
        if cols["stat1"] and cols["team"]:
            ko_df = plot_df.copy()
    
            ko_df["__stat1_lower__"] = ko_df[cols["stat1"]].astype(str).str.lower()
            ko_df = ko_df[ko_df["__stat1_lower__"].str.contains("kick ?out", na=False)]
    
            ko_df = ko_df[ko_df[TEAM_ROLE].isin([TEAM_A, TEAM_B])].copy()
            if not ko_df.empty:
                ko_df["__is_team_a__"] = ko_df[TEAM_ROLE].eq(TEAM_A)
                ko_df["__is_won__"] = ko_df["__stat1_lower__"].str.contains("won", na=False)
                ko_df["__is_lost__"] = ko_df["__stat1_lower__"].str.contains("lost", na=False)
    
                summary = (
                    ko_df.groupby(cols["match_no"])
                    .agg(
                        Own_KO_Won=("__is_won__", lambda x: ((ko_df.loc[x.index, "__is_team_a__"]) & x).sum()),
                        Own_KO_Lost=("__is_lost__", lambda x: ((ko_df.loc[x.index, "__is_team_a__"]) & x).sum()),
                        Opp_KO_Won=("__is_lost__", lambda x: ((~ko_df.loc[x.index, "__is_team_a__"]) & x).sum()),
                        Opp_KO_Lost=("__is_won__", lambda x: ((~ko_df.loc[x.index, "__is_team_a__"]) & x).sum()),
                    )
                    .reset_index()
                )
    
                summary = sort_match_rows(summary)
                left_clubs, right_clubs = zip(*(club_labels([key], match_names) for key in summary[MATCH_KEY]))
                mixed_clubs = len(set(left_clubs)) > 1 or len(set(right_clubs)) > 1
                summary["match_label"] = summary[cols["match_no"]].astype(str).map(
                    lambda x: next((label for label, num in match_labels.items() if str(num) == x), x)
                )
    
                summary = summary.drop(columns=[cols["match_no"]])
                summary = summary.rename(columns={"match_label": "Match"})
                summary["Own KO Index +/-"] = (
                    summary["Own_KO_Won"] - summary["Own_KO_Lost"]
                )
                
                # Reverse Team B perspective for this table only
                summary["Opp KO Index +/-"] = (
                    summary["Opp_KO_Won"] - summary["Opp_KO_Lost"]
                )
                
                summary["Overall KO Index +/-"] = (
                    summary["Own KO Index +/-"]
                    + summary["Opp KO Index +/-"]
                )
    
                summary = summary[[
                    "Match",
                    "Own_KO_Won",
                    "Own_KO_Lost",
                    "Own KO Index +/-",
                    "Opp_KO_Won",
                    "Opp_KO_Lost",
                    "Opp KO Index +/-",
                    "Overall KO Index +/-"
                ]]
    
                if mixed_clubs:
                    summary.insert(1, "Left club", left_clubs)
                    summary.insert(2, "Right club", right_clubs)
                    left_name, right_name = "Left club", "Right club"
                else:
                    left_name, right_name = left_clubs[0], right_clubs[0]

                st.caption(
                    f"The kickout index uses {left_name}'s perspective: positive is favourable. "
                    f"{right_name}'s figures are reversed for this calculation."
                )

                st.dataframe(
                    summary.rename(columns={
                        "Own_KO_Won": f"{left_name} KO Won",
                        "Own_KO_Lost": f"{left_name} KO Lost",
                        "Own KO Index +/-": f"{left_name} KO Index +/-",
                        "Opp_KO_Won": f"{right_name} KO Won",
                        "Opp_KO_Lost": f"{right_name} KO Lost",
                        "Opp KO Index +/-": f"{right_name} KO Index +/-",
                    }).style.set_properties(**{
                        "font-size": "13px"
                    }),
                    hide_index=True,
                    use_container_width=True
                )
            else:
                st.info("No kickout data for current filters.")

        non_score_df = plot_df.copy()
        non_score_df = non_score_df[
            non_score_df[TEAM_ROLE].eq(TEAM_A)
        ]
    
        non_score_df["__stat1_lower__"] = non_score_df[cols["stat1"]].astype(str).str.lower()
        non_score_df["__stat2_lower__"] = non_score_df[cols["stat2"]].astype(str).str.lower()
    
        exclude_events = score_events + miss_events + ["out for 45", "out for 45/65"]
        non_score_df = non_score_df[
            ~non_score_df["__stat1_lower__"].isin(exclude_events)
        ]
    
        if not non_score_df.empty:
            non_score_df["__player_clean__"] = non_score_df[cols["player"]].astype(str).apply(clean_player_name)
            non_score_df["__event_for_table__"] = non_score_df["__stat1_lower__"]
    
            non_score_df.loc[
                non_score_df["__stat2_lower__"].isin([
                    "yellow card",
                    "black card",
                    "red card"
                ]),
                "__event_for_table__"
            ] = non_score_df["__stat2_lower__"]
    
            player_table = (
                non_score_df.groupby(["__player_clean__", "__event_for_table__"])
                .size()
                .unstack(fill_value=0)
                .reset_index()
            )
    
            player_table = player_table[
                player_table["__player_clean__"].notna()
                & (player_table["__player_clean__"].astype(str).str.lower() != "nan")
            ]
    
            player_table["Total"] = player_table.drop(columns="__player_clean__").sum(axis=1)
            player_table = player_table.sort_values(by="Total", ascending=False)
            player_table = player_table.rename(columns={"__player_clean__": "Player"})
    
            drop_cols = ["own kick out lost", "out for 45", "out for 45/65"]
            player_table = player_table.drop(columns=[c for c in drop_cols if c in player_table.columns])
    
            heatmap_numeric_cols = [
                c for c in player_table.columns
                if c not in ["Player", "Total"]
            ]
    
            fig_heat = px.imshow(
                player_table[heatmap_numeric_cols].T,
                x=player_table["Player"],
                y=heatmap_numeric_cols,
                text_auto=True,
                aspect="auto",
                title="Player Non-scoring Activity"
            )
    
            fig_heat.update_layout(
                xaxis_title=None,
                yaxis_title="Metric",
                height=450
            )
    
            st.plotly_chart(
                fig_heat,
                use_container_width=True
            )
    
            st.dataframe(
                player_table.style.set_properties(**{"text-align": "left"}),
                use_container_width=True
            )
            st.markdown(
                "<div style='height:80px;'></div>",
                unsafe_allow_html=True
            )
with tab4:

    test_df = df.copy()

    if cols["match_no"] and match_display_choices:
        test_df = test_df[
            test_df[cols["match_no"]]
            .astype(str)
            .isin(match_display_choices)
        ].copy()

    test_df = test_df.reset_index(drop=True)

    score_events_source = [
        "goal",
        "goal from penalty",
        "goal from free",
        "point",
        "point from free",
        "point from 45",
        "2 pointer",
        "2 pointer from free"
    ]

    test_df["__stat1_lower__"] = (
        test_df[cols["stat1"]]
        .astype(str)
        .str.strip()
        .str.lower()
    )

    source_results = []
    source_labels = dict(zip(
        (TEAM_A, TEAM_B),
        club_labels(test_df[MATCH_KEY].unique(), match_names)
    ))

    if cols["match_no"]:
        match_groups = test_df.groupby(
            test_df[cols["match_no"]].astype(str),
            sort=False
        )
    else:
        match_groups = [("Selected Data", test_df)]

    for match_label, match_source_df in match_groups:

        match_source_df = match_source_df.reset_index(drop=True)

        score_rows = match_source_df[
            match_source_df["__stat1_lower__"].isin(score_events_source)
            & match_source_df[TEAM_ROLE].isin([TEAM_A, TEAM_B])
        ].copy()

        for idx in score_rows.index:
           
            source_result = classify_score_source(
                idx,
                match_source_df,
                cols,
                return_event=True
            )

            if isinstance(source_result, tuple):
                source = source_result[0]
                source_event_row = source_result[1]
            else:
                source = source_result
                source_event_row = None

            team_group = score_rows.loc[idx, TEAM_ROLE]

            source_results.append({
                "Match": match_label,
                "Half": score_rows.loc[idx, cols["half"]],
                "Time": score_rows.loc[idx, cols["time"]],
                "Team": team_group,
                "Club": club_labels([match_label], match_names)[0 if team_group == TEAM_A else 1],
                "Score": score_rows.loc[idx, cols["stat1"]],
                "Source": source,
                "Source Half": source_event_row[cols["half"]] if source_event_row is not None else None,
                "Source Time": source_event_row[cols["time"]] if source_event_row is not None else None,
                "Source Team": source_event_row[cols["team"]] if source_event_row is not None else None,
                "Source Player": source_event_row[cols["player"]] if source_event_row is not None and cols["player"] else None,
                "Source Event": source_event_row[cols["stat1"]] if source_event_row is not None else None,
                "Source X": source_event_row[cols["x"]] if source_event_row is not None else None,
                "Source Y": source_event_row[cols["y"]] if source_event_row is not None else None
            })

    if not source_results:
        st.info("No scoring events for the assigned teams in this selection.")
        st.stop()
    source_table = pd.DataFrame(source_results)

    with st.expander(
        "Source of Score Debug Table",
        expanded=False
    ):
        st.dataframe(
            source_table.drop(columns="Team").rename(columns={"Club": "Team"}),
            use_container_width=True,
            hide_index=True
        )
    st.subheader("Source of Score Summary")
    st.caption(
        "Shows where each team's scores originated from. "
        "% of Scores = percentage of that team's total scores."
    )

    st.markdown(
        "<div style='height:4px;'></div>",
        unsafe_allow_html=True
    )

    source_table["Score_Value"] = (
        source_table["Score"]
        .astype(str)
        .str.strip()
        .str.lower()
        .map({
            "goal": 3,
            "goal from free": 3,
            "goal from penalty": 3,
            "2 pointer": 2,
            "2 pointer from free": 2,
            "point": 1,
            "point from free": 1,
            "point from 45": 1
        })
        .fillna(0)
    )

    source_table["Goals"] = (
        source_table["Score"]
        .astype(str)
        .str.lower()
        .isin([
            "goal",
            "goal from free",
            "goal from penalty"
        ])
        .astype(int)
    )

    source_table["Points"] = (
        source_table["Score"]
        .astype(str)
        .str.lower()
        .isin([
            "point",
            "point from free",
            "point from 45"
        ])
        .astype(int)
    )

    source_table["TwoPointers"] = (
        source_table["Score"]
        .astype(str)
        .str.lower()
        .isin([
            "2 pointer",
            "2 pointer from free"
        ])
        .astype(int)
    )

    source_summary = (
        source_table
        .groupby(["Team", "Source"], as_index=False)
        .agg({
            "Score": "count",
            "Goals": "sum",
            "Points": "sum",
            "TwoPointers": "sum",
            "Score_Value": "sum"
        })
        .rename(columns={"Score": "Scores"})
    )

    source_summary["Score Total"] = (
        source_summary["Goals"].astype(str)
        + "-"
        + (
            source_summary["Points"]
            + (source_summary["TwoPointers"] * 2)
        ).astype(str)
    )

    source_summary["% of Scores"] = (
        source_summary["Scores"]
        / source_summary.groupby("Team")["Scores"]
        .transform("sum")
        * 100
    ).round(0).astype(int).astype(str) + "%"

    source_order = {
        "Turnover Won": 1,
        "Other Team’s Kickout Won": 2,
        "Own Kickout Won": 3,
        "Short Won": 4,
        "Free Won": 5,
        "Won Throw-In": 6,
        "Review Needed": 7
    }

    source_summary["Sort_Order"] = (
        source_summary["Source"]
        .map(source_order)
        .fillna(999)
    )

    source_summary = source_summary[
        [
            "Team",
            "Source",
            "Scores",
            "% of Scores",
            "Score Total",
            "Score_Value",
            "Sort_Order"
        ]
    ].sort_values(
        by=["Team", "Sort_Order"]
    ).drop(columns=["Sort_Order"])

    source_category_order = (
        source_summary
        .groupby("Source")["Score_Value"]
        .sum()
        .sort_values(ascending=True)
        .index
        .tolist()
    )

    source_col1, source_col2 = st.columns([1, 1])

    with source_col1:
        st.dataframe(
            source_summary.assign(Team=source_summary["Team"].map(source_labels)),
            use_container_width=True,
            hide_index=True
        )

    with source_col2:
        fig_source = px.bar(
            source_summary,
            x="Score_Value",
            y="Source",
            color="Team",
            orientation="h",
            text="Score Total",
            title="Source of Score",
            category_orders={
                "Source": source_category_order
            },
            color_discrete_map={
                TEAM_A: "red",
                TEAM_B: "lightgrey"
            }
        )

        for trace in fig_source.data:
            role = trace.name
            club = escape(source_labels[role])
            if trace.hovertemplate:
                trace.hovertemplate = trace.hovertemplate.replace(f"Team={role}", f"Team={club}")
            trace.update(name=club, legendgroup=club)

        fig_source.update_layout(
            height=360,
            margin=dict(l=10, r=10, t=45, b=10),
            yaxis_title=None,
            xaxis_title="Score Value",
            legend_title=None
        )

        st.plotly_chart(
            fig_source,
            use_container_width=True
        )
    st.markdown("---")
    st.subheader("Source Event Trace")

    trace_team_options = sorted(
        source_table["Team"]
        .dropna()
        .astype(str)
        .unique()
        .tolist()
    )

    trace_source_options = sorted(
        source_table["Source"]
        .dropna()
        .astype(str)
        .unique()
        .tolist()
    )

    trace_col1, trace_col2 = st.columns([1, 1])

    with trace_col1:
        selected_trace_team = st.selectbox(
            "Trace Team",
            trace_team_options,
            format_func=source_labels.__getitem__,
            key="trace_team_select"
        )

    with trace_col2:
        selected_trace_source = st.selectbox(
            "Trace Source",
            trace_source_options,
            key="trace_source_select"
        )
    show_trace_player_names = st.checkbox(
        "Show Player Names",
        value=False,
        key="show_trace_player_names"
    )

    trace_df = source_table[
        (source_table["Team"] == selected_trace_team)
        & (source_table["Source"] == selected_trace_source)
    ].copy()

    trace_display_cols = [
        "Half",
        "Time",
        "Score",
        "Source",
        "Source Player"
    ]

    trace_display_cols = [
        col for col in trace_display_cols
        if col in trace_df.columns
    ]
    trace_map_df = trace_df.copy()

    trace_map_df["Source X"] = pd.to_numeric(
        trace_map_df["Source X"],
        errors="coerce"
    )

    trace_map_df["Source Y"] = pd.to_numeric(
        trace_map_df["Source Y"],
        errors="coerce"
    )

    trace_map_df = trace_map_df[
        trace_map_df["Source X"].notna()
        & trace_map_df["Source Y"].notna()
    ].copy()

    if not trace_map_df.empty:

        trace_map_df["__source_x_plot__"] = (
            x_left
            + (trace_map_df["Source X"] / 100.0)
            * (x_right - x_left)
        )

        trace_map_df["__source_y_plot__"] = trace_map_df["Source Y"]

        trace_map_df["__source_x_plot_flipped__"] = (
            100
            - trace_map_df["__source_x_plot__"]
        )

        trace_map_df["__source_y_plot_flipped__"] = (
            100
            - trace_map_df["__source_y_plot__"]
        )

        trace_matches = trace_map_df["Match"].unique()
        trace_fig = make_pitch_figure(
            title="Source Event Locations",
            goal_names=club_labels(trace_matches, match_names) if len(trace_matches) == 1 else (None, None),
        )

        trace_score_series = (
            trace_map_df["Score"]
            .astype(str)
            .str.strip()
            .str.lower()
        )

        trace_goals = trace_score_series.isin([
            "goal",
            "goal from free",
            "goal from penalty"
        ]).sum()

        trace_points = trace_score_series.isin([
            "point",
            "point from free",
            "point from 45"
        ]).sum()

        trace_two_pointers = trace_score_series.isin([
            "2 pointer",
            "2 pointer from free"
        ]).sum()

        trace_score_points = (
            trace_points
            + (trace_two_pointers * 2)
        )

        trace_score_value = (
            (trace_goals * 3)
            + trace_score_points
        )

        trace_score_label = (
            f"{trace_goals}-{trace_score_points} "
            f"({trace_score_value})"
        )

        trace_fig.add_annotation(
            x=0.80,
            y=1.040,
            xref="paper",
            yref="paper",
            text=(
                "<b>Score Value:</b> "
                f"{trace_score_label}"
            ),
            showarrow=False,
            font=dict(
                size=14,
                color="black"
            ),
            bgcolor="white",
            bordercolor="black",
            borderwidth=1,
            borderpad=6
        )

        trace_fig.add_trace(
            go.Scatter(
                x=trace_map_df["__source_x_plot_flipped__"],
                y=trace_map_df["__source_y_plot_flipped__"],
                mode="markers+text",
                text=(
                    trace_map_df["Score"]
                    .astype(str)
                    .str.lower()
                    .map({
                        "point": "P",
                        "point from free": "P",
                        "point from 45": "P",
                        "goal": "G",
                        "goal from free": "G",
                        "goal from penalty": "G",
                        "2 pointer": "2P",
                        "2 pointer from free": "2P"
                    })
                    .fillna("")
                ),
                textposition="top center",
                textfont=dict(
                    size=12,
                    color="white"
                ),
                marker=dict(
                    size=12,
                    color="#FF0000",
                    opacity=0.85,
                    line=dict(
                        color="#FFFFFF",
                        width=2
                    )
                ),
                hovertext=(
                    "Time: "
                    + trace_map_df["Source Time"].astype(str)
                    + "<br>Team: "
                    + trace_map_df["Source Team"].astype(str)
                    + "<br>Player: "
                    + trace_map_df["Source Player"].astype(str)
                    + "<br>Event: "
                    + trace_map_df["Source Event"].astype(str)
                    + "<br>Score: "
                    + trace_map_df["Score"].astype(str)
                ),
                hoverinfo="text",
                showlegend=False
            )
        )
        if show_trace_player_names:
            trace_player_labels = (
                trace_map_df["Source Player"]
                .astype(str)
                .apply(clean_player_name)
                .apply(
                    lambda name: "".join(
                        word[0].upper() + "".join(
                            char.upper()
                            for char in word[1:]
                            if char.isupper()
                        )
                        for word in str(name).split()
                        if word
                    )
                )
            )

            trace_fig.add_trace(
                go.Scatter(
                    x=trace_map_df["__source_x_plot_flipped__"],
                    y=(
                        trace_map_df["__source_y_plot_flipped__"]
                        + 1.8
                    ),
                    mode="text",
                    text=trace_player_labels,
                    textposition="middle center",
                    textfont=dict(
                        size=13,
                        color="yellow"
                    ),
                    hoverinfo="skip",
                    showlegend=False
                )
            )
        trace_map_col, trace_table_col = st.columns(
            [2, 1],
            gap="small"
        )

        with trace_map_col:
            st.plotly_chart(
                trace_fig,
                use_container_width=True
            )

        with trace_table_col:
            with st.expander(
                "Source Event Trace Table",
                expanded=True
            ):
                st.dataframe(
                    trace_df[trace_display_cols],
                    use_container_width=True,
                    hide_index=True,
                    height=760
                )

