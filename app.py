import sys
for _pkg, _attr in (("pyarrow", "Table"), ("pandas", "Series")):
    if _pkg in sys.modules and not hasattr(sys.modules[_pkg], _attr):
        for _mod in [k for k in list(sys.modules) if k == _pkg or k.startswith(_pkg + ".")]:
            sys.modules.pop(_mod, None)
import pyarrow
import pandas
import streamlit as st
import streamlit.components.v1 as components
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import random
import re
import uuid
from urllib.parse import urlencode
from challenges import CHALLENGES, CONDITIONS, step_setup, GLOSSARY, SPHERE_GLOSSARY, glossary_for_step
from study_session import normalize_study_code, condition_for_code, encode_resume, decode_resume, input_format
from latex2mathml.converter import convert as latex_to_mathml

# Update these IDs after importing new survey copies. Keep query parameters
# out of the base URLs: language and study parameters are appended below.
POST_SURVEY_URL = "https://umfrage.uni-leipzig.de/index.php/778238"
PRE_SURVEY_URL = "https://umfrage.uni-leipzig.de/index.php/861912"
# Isolates standalone refresh checkpoints; never sent as a participant code.
STANDALONE_RESUME_KEY = "standalone"

st.set_page_config(page_title="Interactive Polarization Challenges", layout="wide")

# Give the visualizations more horizontal room, including on smaller screens.
st.markdown("""
<style>
[data-testid="stMainBlockContainer"] {
    padding-left: clamp(0.75rem, 1.5vw, 1.5rem);
    padding-right: clamp(0.75rem, 1.5vw, 1.5rem);
}
/* Wrap 4-column parameter blocks into a 2x2 grid on tablet/medium screens
   so nested slider + number input pairs have enough room for 3 decimals. */
@media (min-width: 641px) and (max-width: 1350px) {
    [data-testid="stMainBlockContainer"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(4):last-child) {
        flex-wrap: wrap;
    }
    [data-testid="stMainBlockContainer"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(4):last-child) > [data-testid="stColumn"] {
        flex: 1 1 calc(50% - 1rem) !important;
        min-width: calc(50% - 1rem) !important;
    }
}
/* Keep slider + number input side-by-side and readable on mobile screens. */
[data-testid="stColumn"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child { min-width: 8.25rem !important; }
@media (max-width: 640px) {
    [data-testid="stColumn"] [data-testid="stHorizontalBlock"] {
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center;
        gap: 0.5rem;
    }
    [data-testid="stColumn"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:first-child {
        flex: 1 1 65% !important;
        min-width: 0 !important;
    }
    [data-testid="stColumn"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:last-child {
        flex: 0 0 8.25rem !important;
        min-width: 8.25rem !important;
    }
}
</style>
""", unsafe_allow_html=True)

scroll_slot = st.empty()

# A keyed custom component retains its iframe when its figure arguments change.
# Keep Plotly's graph and camera state in that iframe, rather than recreating
# a native st.plotly_chart whose ID includes the changing figure JSON.
@st.cache_resource
def _camera_component_directory(version="2026-10-26-unified-fonts"):
    from pathlib import Path
    import tempfile
    from plotly.offline import get_plotlyjs

    directory = Path(tempfile.mkdtemp(prefix="polarization_plotly_"))
    # Serve the JS bundled with the installed Plotly; no CDN is required.
    (directory / "plotly.min.js").write_text(get_plotlyjs().replace("if(h&&h!==1)", "if(false)"), encoding="utf-8")
    (directory / "index.html").write_text(r'''<!doctype html>
<html><head><meta charset="utf-8">
<style>
html, body { margin: 0; padding: 0; overflow: hidden; touch-action: pan-y; }
#chart, #chart .svg-container, #chart .main-svg { width: 100%; touch-action: pan-y; }
#error { color: #b00020; font: 14px sans-serif; white-space: pre-wrap; }
</style>
<script src="plotly.min.js"></script>
</head><body><div id="chart"></div><div id="error" role="alert"></div>
<script>
(() => {
    const chart = document.getElementById("chart");
    const errorBox = document.getElementById("error");
    const clone = value => JSON.parse(JSON.stringify(value));
    const STACK_BREAKPOINT = 800;
    let revision = null;
    let roles = {};
    let cameras = {};
    let lastArgs = null;
    let lastStacked = null;
    let initialized = false;
    let rendering = false;
    let pending = null;
    let busy = false;

    function send(type, payload = {}) {
        window.parent.postMessage({isStreamlitMessage: true, type, ...payload}, "*");
    }

    function isStacked(sceneCount) {
        return sceneCount > 1 && chart.clientWidth > 0 && chart.clientWidth < STACK_BREAKPOINT;
    }

    function rememberCamera(event) {
        if (rendering) return;
        for (const [scene, role] of Object.entries(roles)) {
            const prefix = scene + ".camera";
            if (event[prefix]) cameras[role] = clone(event[prefix]);
            // Also accept Plotly's flattened relayout updates.
            for (const [key, value] of Object.entries(event)) {
                if (!key.startsWith(prefix + ".")) continue;
                const path = key.slice(prefix.length + 1).split(".");
                if (!path.every(part => /^(eye|center|up|projection|x|y|z|type)$/.test(part))) continue;
                let target = cameras[role] ||= {};
                for (const part of path.slice(0, -1)) target = target[part] ||= {};
                target[path[path.length - 1]] = clone(value);
            }
        }
    }

    async function render(args) {
        lastArgs = args;
        const figure = JSON.parse(args.figure_json);
        // Streamlit sends its resolved theme separately from component args.
        // This includes the OS preference when the app follows system settings.
        const theme = args.streamlit_theme || {};
        const dark = theme.base === "dark" || (!theme.base &&
            window.matchMedia("(prefers-color-scheme: dark)").matches);
        const background = theme.backgroundColor || (dark ? "#0e1117" : "#ffffff");
        const surface = theme.secondaryBackgroundColor || (dark ? "#262730" : "#f0f2f6");
        const foreground = theme.textColor || (dark ? "#fafafa" : "#31333f");
        const grid = dark ? "#454852" : "#d6d9df";
        document.body.style.backgroundColor = background;
        document.body.style.color = foreground;
        document.documentElement.style.colorScheme = dark ? "dark" : "light";
        errorBox.style.color = dark ? "#ff9b9b" : "#b00020";
        roles = args.scene_roles;
        const roleOrder = {incident: 0, spatial: 1, transmitted: 2};
        const sceneEntries = Object.entries(roles).sort(
            (a, b) => (roleOrder[a[1]] ?? 99) - (roleOrder[b[1]] ?? 99)
        );
        const stacked = isStacked(sceneEntries.length);
        if (revision !== args.revision) {
            revision = args.revision;
            cameras = {}; // Deliberately reset on a new tutorial step.
        } else if (lastStacked !== null && lastStacked !== stacked) {
            delete cameras.spatial;
        }
        lastStacked = stacked;
        const layout = figure.layout || {};
        layout.paper_bgcolor = background;
        layout.plot_bgcolor = background;
        layout.font = {...layout.font, color: foreground};
        if (theme.font) layout.font.family = theme.font;
        for (const trace of figure.data || []) {
            if (trace.meta?.role === "jones_reference_labels" || trace.meta?.role === "themed_3d_label") {
                trace.textfont = {...trace.textfont, color: foreground};
            }
        }
        layout.legend = {...layout.legend, bgcolor: background,
            font: {...layout.legend?.font, color: foreground}};
        layout.hoverlabel = {...layout.hoverlabel, bgcolor: surface,
            font: {...layout.hoverlabel?.font, color: foreground}};
        layout.modebar = {...layout.modebar, bgcolor: background,
            color: foreground, activecolor: theme.primaryColor || foreground};
        for (const annotation of layout.annotations || []) {
            annotation.font = {...annotation.font, color: foreground};
        }
        let effectiveHeight = args.height;
        if (!stacked && chart.clientWidth > 1400) {
            effectiveHeight = Math.round(args.height * Math.min(1.35, chart.clientWidth / 1400));
        }
        if (stacked) {
            // Top-to-bottom order on narrow screens: first Poincare sphere,
            // then spatial graph, then second Poincare sphere (when present).
            const yDomains = sceneEntries.length === 3
                ? [[0.71, 1.0], [0.345, 0.655], [0.0, 0.29]]
                : [[0.55, 1.0], [0.0, 0.475]];
            effectiveHeight = sceneEntries.length === 3 ? 1180 : 800;
            layout.margin = {...layout.margin, t: 55, b: 80};
            layout.legend = {...layout.legend, y: -0.02};
            sceneEntries.forEach(([scene], index) => {
                layout[scene] ||= {};
                // Inset horizontal domain slightly on stacked mobile layouts so
                // swiping near the screen edges scrolls the page comfortably.
                layout[scene].domain = {x: [0.06, 0.94], y: yDomains[index]};
                const annotation = layout.annotations?.[index];
                if (annotation) {
                    annotation.x = 0.5;
                    annotation.xanchor = "center";
                    annotation.y = yDomains[index][1];
                    annotation.yanchor = "bottom";
                    annotation.yshift = 4;
                }
            });
        }
        layout.autosize = true;
        delete layout.width;
        layout.height = effectiveHeight;
        layout.uirevision = revision;
        for (const [scene, role] of sceneEntries) {
            layout[scene] ||= {};
            layout[scene].bgcolor = background;
            for (const name of ["xaxis", "yaxis", "zaxis"]) {
                const axis = layout[scene][name] ||= {};
                Object.assign(axis, {color: foreground, backgroundcolor: surface,
                    gridcolor: grid, zerolinecolor: grid, linecolor: grid});
                axis.tickfont = {...axis.tickfont, color: foreground};
                if (axis.title && typeof axis.title === "object") {
                    axis.title.font = {...axis.title.font, color: foreground};
                }
            }
            // A scene number can change meaning when spheres are toggled.
            layout[scene].uirevision = revision + ":" + role;
            if (cameras[role]) layout[scene].camera = clone(cameras[role]);
            else if (layout[scene].camera) {
                // Fit the initial wave view to its available width. Only do
                // this on a new step/reset, preserving subsequent user views.
                if (role === "spatial" && sceneEntries.length > 1) {
                    const domainX = layout[scene].domain.x;
                    const domainY = layout[scene].domain.y;
                    const plotWidth = Math.max(1, chart.clientWidth - layout.margin.l - layout.margin.r);
                    const sceneWidth = Math.max(1, plotWidth * (domainX[1] - domainX[0]));
                    const plotHeight = effectiveHeight - layout.margin.t - layout.margin.b;
                    const sceneHeight = Math.max(1, plotHeight * (domainY[1] - domainY[0]));
                    const aspect = layout[scene].aspectratio.x;
                    const scale = Math.max(0.58, sceneHeight / sceneWidth * (aspect >= 4 ? 1.32 : 1.08));
                    const eye = layout[scene].camera.eye;
                    for (const axis of ["x", "y", "z"]) eye[axis] *= scale;
                }
                cameras[role] = clone(layout[scene].camera);
            }
        }
        chart.style.height = effectiveHeight + "px";
        send("streamlit:setFrameHeight", {height: effectiveHeight});
        rendering = true;
        try {
            await Plotly.react(chart, figure.data, layout, {...args.config, responsive: true});
            if (!initialized) {
                chart.on("plotly_relayout", rememberCamera);
                initialized = true;
            }
            errorBox.textContent = "";
        } finally {
            rendering = false;
        }
    }

    async function drain() {
        if (busy) return;
        busy = true;
        try {
            while (pending) {
                const args = pending;
                pending = null;
                try { await render(args); }
                catch (error) {
                    errorBox.textContent = "Chart rendering failed: " + error.message;
                    send("streamlit:setFrameHeight", {height: args.height + 60});
                    console.error(error);
                }
            }
        } finally { busy = false; }
    }

    window.addEventListener("message", event => {
        if (event.source !== window.parent || event.data?.type !== "streamlit:render") return;
        pending = {...event.data.args, streamlit_theme: event.data.theme};
        void drain();
    });
    let resizeFrame;
    new ResizeObserver(() => {
        cancelAnimationFrame(resizeFrame);
        resizeFrame = requestAnimationFrame(() => {
            if (!initialized || rendering) return;
            if (lastArgs && isStacked(Object.keys(roles).length) !== lastStacked) {
                pending = lastArgs;
                void drain();
            } else {
                Plotly.Plots.resize(chart);
            }
        });
    }).observe(document.body);
    send("streamlit:componentReady", {apiVersion: 1});
})();
</script></body></html>''', encoding="utf-8")
    return str(directory)


def show_camera_preserving_plot(fig, config, scene_roles, revision):
    component = components.declare_component(
        "polarization_camera_plot",
        path=_camera_component_directory(),
    )
    component(
        figure_json=fig.to_json(),
        config=config,
        scene_roles=scene_roles,
        revision=revision,
        height=int(fig.layout.height or 700),
        key="polarization_visualization",
        default=None,
    )



# --- 0. STUDY CODE, REFRESH RECOVERY & LANDING PAGE ---
# "pid" is the existing LimeSurvey field name; its value is the hand-generated
# study code, not a survey response ID or a newly generated participant ID.
study_code = normalize_study_code(st.query_params.get("pid", ""))
# The main-phase surveys and applet are English-only, including older links.
survey_language = "en"

if "pid" in st.query_params and study_code is None:
    st.title("Polarization of Light")
    st.warning("Your study code is missing or invalid. Please open the tutorial using the link at the end of the first survey. If you need help, contact the study team.")
    st.link_button("Open the first survey", PRE_SURVEY_URL + "?lang=en")
    st.stop()

if "study_code" not in st.session_state or st.session_state.study_code != study_code:
    # Changing code or switching between study and standalone use starts fresh.
    st.session_state.clear()
    # Standalone visitors are randomly assigned to a condition (persisted in the URL on refresh).
    url_journey = st.query_params.get("journey")
    journey = (
        condition_for_code(study_code)
        if study_code
        else (url_journey if url_journey in CONDITIONS else random.choice(list(CONDITIONS)))
    )
    resume_token = st.query_params.get("resume", "")
    restored = decode_resume(resume_token, study_code or STANDALONE_RESUME_KEY, journey)
    st.session_state.update(step_setup(journey, 0))
    st.session_state.update(
        study_code=study_code, assigned_journey=journey, current_challenge=journey,
        current_step=0, tutorial_initialized=True, show_landing=restored is None,
        show_hint=False, solution_origin=None, view_reset=0,
    )
    if restored is not None:
        st.session_state.update(restored)
    elif resume_token:
        st.info("The saved page could not be restored. Please start the tutorial again."
                + (" Your study group is unchanged." if study_code else ""))
st.session_state.survey_language = survey_language


def save_browser_progress():
    # Batch the URL update. No database, timing records, or action log is written.
    params = st.query_params.to_dict()
    params.update(journey=st.session_state.assigned_journey,
                  lang=st.session_state.survey_language)
    if st.session_state.study_code:
        params["pid"] = st.session_state.study_code
    else:
        params.pop("pid", None)
    if st.session_state.show_landing:
        params.pop("resume", None)
    else:
        params["resume"] = encode_resume(
            st.session_state.study_code or STANDALONE_RESUME_KEY, st.session_state)
    if params != st.query_params.to_dict():
        st.query_params.from_dict(params)

if st.session_state.show_landing:
    st.title("Welcome to this Interactive Polarization Applet")

    if study_code:
        st.markdown("""
    Thank you for participating in this study! In this module, you will interactively explore the physics of light polarization. During the study, please do not use any external tools including pen and paper.

    Before we begin, please read how the interface works:
        """)
    else:
        st.markdown("""
    Explore the physics of light polarization with this interactive tutorial.

    Before we begin, please read how the interface works:
        """)

    st.markdown(
        """
        <div style="background-color: #fff9c4; color: black; padding: 15px; border-radius: 8px; border: 2px solid #fbc02d; margin-bottom: 10px;">
            📖 <b>1. The Setting:</b> Each step begins with an explanation box like this one, introducing the physical concepts.
        </div>

        <div style="background-color: #ffe0b2; color: black; padding: 15px; border-radius: 8px; border: 2px solid #ff9800; margin-bottom: 10px;">
            🎯 <b>2. The Task:</b> You will be given a specific objective. You must adjust the sliders or type the exact values into the number boxes to find the correct optical parameters using the 3D visualizations below.
        </div>

        <div style="background-color: #e8f5e9; color: black; padding: 15px; border-radius: 8px; border: 2px solid #4caf50; margin-bottom: 10px;">
            💡 <b>3. Getting Help:</b> If you don't know how to proceed, you can use the <b>Show Hint</b> button below the applet. If you are entirely stuck, you can automatically apply example settings using the <b>Show Solution</b> button at the bottom right.
        </div>

        <div style="background-color: #e3f2fd; color: black; padding: 15px; border-radius: 8px; border: 2px solid #2196f3; margin-bottom: 25px;">
            🎓 <b>4. Moving Forward:</b> When your sliders hit the correct values, an explanation box like this one will appear at the bottom. <b>Make sure to read it carefully</b>, and then proceed using the <b>Next Step</b> button. <b>Back</b> opens the previous page in its solved state; <b>Reset</b> restores the current page’s starting settings.
        </div>
        """,
        unsafe_allow_html=True
    )

    st.markdown("<br>", unsafe_allow_html=True)

    col1, col2, col3 = st.columns([1, 1.5, 1])
    with col2:
        if st.button("🚀 I understand, start the tutorial!", use_container_width=True):
            st.session_state.show_landing = False
    
            st.rerun()

    # Stop the rest of the script from running while the landing page is active
    save_browser_progress()
    st.stop()

# --- 1. TUTORIAL NAVIGATION ---


def _invalidate_synced_tracking():
    for _bkey in ("E_x_amp", "phase_relative_pi", "wp_angle_deg", "retardance_pi", "pol_angle_deg"):
        st.session_state.pop(f"{_bkey}_last_base", None)


def load_step_setup(challenge_name, step_index, solved=False):
    st.session_state.update(step_setup(challenge_name, step_index, solved))
    st.session_state.solution_origin = "review" if solved else None
    _invalidate_synced_tracking()



def reset_challenge():
    st.session_state.show_hint = False
    load_step_setup(st.session_state.current_challenge, st.session_state.current_step)
    st.session_state.view_reset = st.session_state.get("view_reset", 0) + 1
    save_browser_progress()


def back_step():
    if st.session_state.current_step > 0:
        st.session_state.current_step -= 1
        st.session_state.show_hint = False
        st.session_state.scroll_to_top = True
        load_step_setup(st.session_state.current_challenge, st.session_state.current_step, solved=True)



def next_step():
    max_step = len(CHALLENGES[st.session_state.current_challenge]["steps"]) - 1
    if st.session_state.current_step < max_step:
        st.session_state.current_step += 1
    st.session_state.show_hint = False
    st.session_state.scroll_to_top = True
    load_step_setup(st.session_state.current_challenge, st.session_state.current_step)
    save_browser_progress()


def toggle_hint():
    st.session_state.show_hint = not st.session_state.show_hint
    save_browser_progress()


def solve_challenge():
    challenge_name = st.session_state.current_challenge
    step_index = st.session_state.current_step
    step_data = CHALLENGES[challenge_name]["steps"][step_index]

    load_step_setup(challenge_name, step_index)

    for k, v in step_data.get("solution", {}).items():
        st.session_state[k] = v
    _invalidate_synced_tracking()
    st.session_state.solution_origin = "shown"
    save_browser_progress()


# Keep the study restriction effective even on the completion page.
sphere_allowed = CONDITIONS.get(st.session_state.current_challenge, {"sphere": True})["sphere"]
if not sphere_allowed:
    st.session_state.show_poincare = False

# --- 2. PHYSICS EXTRACTION & SIMULATION ---
_SYNCED_SPECS = (
    ("E_x_amp", 0.0, 1.0, 0.001),
    ("phase_relative_pi", 0.0, 2.0, 0.125),
    ("wp_angle_deg", 0.0, 180.0, 0.5),
    ("retardance_pi", 0.0, 2.0, 0.125),
    ("pol_angle_deg", 0.0, 180.0, 1.0),
)


def _clamp_step(value, min_val, max_val, step_val):
    decimals = len(str(step_val).rstrip("0").partition(".")[2])
    clamped = min(float(max_val), max(float(min_val), float(value)))
    return round(clamped, decimals)


for _bkey, _min_v, _max_v, _step_v in _SYNCED_SPECS:
    if _bkey not in st.session_state:
        continue
    _skey, _nkey, _lkey = f"{_bkey}_slider", f"{_bkey}_num", f"{_bkey}_last_base"
    st.session_state[f"{_bkey}_cb_done"] = None
    _bval = float(st.session_state[_bkey])
    if _lkey not in st.session_state or abs(float(st.session_state[_lkey]) - _bval) > 1e-9:
        _cval = _clamp_step(_bval, _min_v, _max_v, _step_v)
        st.session_state[_skey] = _cval
        st.session_state[_nkey] = _cval
        st.session_state[_lkey] = _bval
        st.session_state[f"{_bkey}_b_slider"] = _cval
        st.session_state[f"{_bkey}_b_num"] = _cval
        st.session_state[f"{_bkey}_pending_s"] = set()
        st.session_state[f"{_bkey}_pending_n"] = set()

E_x_amp = min(1.0, max(0.0, float(st.session_state.E_x_amp)))
E_y_amp = np.sqrt(max(0.0, 1.0 - E_x_amp ** 2))
phase_relative = st.session_state.phase_relative_pi * np.pi

wp_angle = np.deg2rad(st.session_state.wp_angle_deg) if st.session_state.insert_wp else 0.0
retardance = st.session_state.retardance_pi * np.pi if st.session_state.insert_wp else 0.0

pol_angle = np.deg2rad(st.session_state.pol_angle_deg) if st.session_state.insert_pol else 0.0

z_start, z_wp_in = 0, 10
wp_thickness = (0.4 + 3.8 * st.session_state.retardance_pi) if st.session_state.insert_wp else 5.0
z_wp_out = z_wp_in + wp_thickness
z_pol = 25
z_end = 35 if st.session_state.insert_pol else 25
resolution = 600
z = np.linspace(z_start, z_end, resolution)
k = 2 * np.pi / 2.0

Ex, Ey, zeros = np.zeros_like(z), np.zeros_like(z), np.zeros_like(z)

cos_t, sin_t = np.cos(wp_angle), np.sin(wp_angle)
cos_p, sin_p = np.cos(pol_angle), np.sin(pol_angle)

J_pol = np.array([[cos_p ** 2, cos_p * sin_p],
                  [cos_p * sin_p, sin_p ** 2]]) if st.session_state.insert_pol else np.eye(2)

E_in_c_origin = np.array([E_x_amp * np.exp(1j * 0), E_y_amp * np.exp(1j * phase_relative)])


def prop_vacuum(E, distance):
    return E * np.exp(1j * k * distance)


def apply_wp(E_in):
    R_minus = np.array([[cos_t, sin_t], [-sin_t, cos_t]])
    R_plus = np.array([[cos_t, -sin_t], [sin_t, cos_t]])
    P_wp = np.array([[np.exp(1j * k * (z_wp_out - z_wp_in)), 0],
                     [0, np.exp(1j * (k * (z_wp_out - z_wp_in) + retardance))]])
    return R_plus @ P_wp @ R_minus @ E_in


E_at_wp_in = prop_vacuum(E_in_c_origin, z_wp_in)
E_at_wp_out = apply_wp(E_at_wp_in)
E_at_pol_in = prop_vacuum(E_at_wp_out, z_pol - z_wp_out)
E_at_pol_out = J_pol @ E_at_pol_in

intensity_percent = (np.abs(E_at_pol_out[0]) ** 2 + np.abs(E_at_pol_out[1]) ** 2) * 100

for i, zi in enumerate(z):
    if zi < z_wp_in:
        Ex[i] = E_x_amp * np.cos(k * zi)
        Ey[i] = E_y_amp * np.cos(k * zi + phase_relative)
    elif z_wp_in <= zi <= z_wp_out:
        E_fs = np.array([[cos_t, sin_t], [-sin_t, cos_t]]) @ prop_vacuum(E_in_c_origin, z_wp_in)
        delta_phase = retardance * ((zi - z_wp_in) / (z_wp_out - z_wp_in))
        delta_z = zi - z_wp_in
        P = np.array([[np.exp(1j * k * delta_z), 0],
                      [0, np.exp(1j * (k * delta_z + delta_phase))]])
        E_xy_out = np.array([[cos_t, -sin_t], [sin_t, cos_t]]) @ (P @ E_fs)
        Ex[i], Ey[i] = np.real(E_xy_out[0]), np.real(E_xy_out[1])
    elif z_wp_out < zi <= z_pol:
        delta_z = zi - z_wp_out
        E_vac = prop_vacuum(E_at_wp_out, delta_z)
        Ex[i] = np.abs(E_vac[0]) * np.cos(np.angle(E_vac[0]))
        Ey[i] = np.abs(E_vac[1]) * np.cos(np.angle(E_vac[1]))
    else:
        delta_z = zi - z_pol
        E_final = prop_vacuum(E_at_pol_out, delta_z)
        Ex[i] = np.abs(E_final[0]) * np.cos(np.angle(E_final[0]))
        Ey[i] = np.abs(E_final[1]) * np.cos(np.angle(E_final[1]))

S_in = np.zeros(3)
S_in[0] = E_x_amp ** 2 - E_y_amp ** 2
S_in[1] = 2 * E_x_amp * E_y_amp * np.cos(phase_relative)
S_in[2] = 2 * E_x_amp * E_y_amp * np.sin(phase_relative)

A_x_wp = np.abs(E_at_wp_out[0])
A_y_wp = np.abs(E_at_wp_out[1])
delta_wp = np.angle(E_at_wp_out[1]) - np.angle(E_at_wp_out[0])

S_out = np.zeros(3)
S_out[0] = A_x_wp ** 2 - A_y_wp ** 2
S_out[1] = 2 * A_x_wp * A_y_wp * np.cos(delta_wp)
S_out[2] = 2 * A_x_wp * A_y_wp * np.sin(delta_wp)

S_pol_axis = np.array([np.cos(2 * pol_angle), np.sin(2 * pol_angle), 0])

if st.session_state.insert_pol:
    S_final = S_pol_axis.tolist() if intensity_percent > 1e-10 else None
elif st.session_state.insert_wp:
    S_final = S_out.tolist()
else:
    S_final = S_in.tolist()

# Bundle all calculated states for evaluation
derived_state = {
    "S_in": S_in.tolist(),
    "S_out": S_out.tolist(),
    "S_final": S_final,
    "intensity_percent": intensity_percent
}


def check_target_met(target_dict, derived):
    if not target_dict: return True
    for key, expected in target_dict.items():
        actual = derived.get(key, st.session_state.get(key))

        if actual is None:
            return False

        if isinstance(actual, np.ndarray):
            actual = actual.tolist()

        tol = 0.05 if key == "intensity_percent" or key.endswith("_deg") else 0.0005
        if isinstance(expected, list):
            if isinstance(actual, list):
                if len(expected) > 0 and isinstance(expected[0], list):
                    if not any(np.allclose(actual, e, atol=0.002, rtol=0) for e in expected): return False
                else:
                    if not np.allclose(actual, expected, atol=0.002, rtol=0): return False
            else:
                if not any(abs(actual - e) <= tol for e in expected): return False

        elif type(expected) in (float, int) and type(actual) in (float, int, np.float64, np.float32):
            if abs(actual - expected) > tol: return False
        else:
            if actual != expected: return False
    return True


# --- 3. UI: HEADER AND TUTORIAL BOX ---
st.markdown(
    '<div id="polarization-page-top"></div>',
    unsafe_allow_html=True,
)
st.title("Polarization of Light")


challenge_data = CHALLENGES[st.session_state.current_challenge]["steps"]
st.session_state.current_step = max(0, min(st.session_state.current_step, len(challenge_data) - 1))
step_data = challenge_data[st.session_state.current_step]
is_last_step = st.session_state.current_step >= len(challenge_data) - 1
if is_last_step and not study_code:
    # Keep the study's shared instructions intact for participants.
    step_data = {**step_data, "text": (
        "<b>Tutorial Completed!</b><br>Congratulations, you have finished the "
        "interactive physics module. Feel free to keep exploring the optical "
        "elements below or revisit earlier pages.<br>"
    )}


def process_math(text):
    if not text:
        return ""

    def replace_block(match):
        code = match.group(1).strip()
        if not code: return ""
        try:
            mathml = latex_to_mathml(code, display="block")
            return f"<div style='text-align: center; margin: 15px 0; font-size: 110%;'>{mathml}</div>"
        except Exception:
            return f"$$ {code} $$"

    def replace_inline(match):
        code = match.group(1).strip()
        if not code: return ""
        try:
            return latex_to_mathml(code)
        except Exception:
            return f"${code}$"

    text = re.sub(r'\$\$(.*?)\$\$', replace_block, text, flags=re.DOTALL)
    text = re.sub(r'\$(.*?)\$', replace_inline, text, flags=re.DOTALL)
    return text


processed_text = process_math(step_data.get('text', ''))
processed_task = process_math(step_data.get('task', ''))

if processed_text:
    st.markdown(
        f"<div style='background-color: #fff9c4; color: black; padding: 20px; border-radius: 8px; font-size: 16px; border: 2px solid #fbc02d; margin-bottom: 15px;'><div style='line-height: 1.6;'>📖 {processed_text}</div></div>",
        unsafe_allow_html=True)
if processed_task:
    st.markdown(
        f"<div style='background-color: #ffe0b2; color: black; padding: 15px; border-radius: 8px; font-size: 16px; border: 2px solid #ff9800; margin-bottom: 15px;'><div style='line-height: 1.6;'>🎯 <b>Task:</b> {processed_task}</div></div>",
        unsafe_allow_html=True)

if step_data.get("example"):
    with st.expander("🧩 Worked operator example"):
        st.markdown(process_math(step_data["example"]), unsafe_allow_html=True)

target_met = check_target_met(step_data.get("target", {}), derived_state)
if is_last_step and st.session_state.current_challenge != "Free Play":
    st.success("Challenge Completed!")


def create_synced_input(label, min_val, max_val, step_val, base_key):
    slider_key = f"{base_key}_slider"
    num_key = f"{base_key}_num"
    is_disabled = base_key in st.session_state.get("disable_keys", [])
    number_format = input_format(step_val)

    last_key = f"{base_key}_last_base"
    b_slider_key = f"{base_key}_b_slider"
    b_num_key = f"{base_key}_b_num"
    pending_s_key = f"{base_key}_pending_s"
    pending_n_key = f"{base_key}_pending_n"
    done_key = f"{base_key}_cb_done"
    st.session_state[done_key] = None
    target_val = _clamp_step(st.session_state[base_key], min_val, max_val, step_val)
    if (slider_key not in st.session_state) or abs(float(st.session_state[slider_key]) - target_val) > 1e-9:
        st.session_state[slider_key] = target_val
    if (num_key not in st.session_state) or abs(float(st.session_state[num_key]) - target_val) > 1e-9:
        st.session_state[num_key] = target_val
    if b_slider_key not in st.session_state:
        st.session_state[b_slider_key] = target_val
    if b_num_key not in st.session_state:
        st.session_state[b_num_key] = target_val

    def sync_from_slider():
        raw_s = _clamp_step(st.session_state[slider_key], min_val, max_val, step_val)
        raw_n = (
            _clamp_step(st.session_state[num_key], min_val, max_val, step_val)
            if num_key in st.session_state
            else raw_s
        )
        if st.session_state.get(done_key) == (raw_s, raw_n):
            return
        prev_bn = st.session_state.get(b_num_key, raw_n)
        pending_n = st.session_state.get(pending_n_key, set())
        if abs(raw_n - prev_bn) > 1e-9 and raw_n not in pending_n:
            st.session_state[b_slider_key] = raw_s
            return
        st.session_state[b_slider_key] = raw_s
        st.session_state[b_num_key] = raw_n
        pend_n = set(pending_n)
        pend_n.update((raw_n, raw_s))
        st.session_state[pending_n_key] = pend_n
        st.session_state[pending_s_key] = set()
        st.session_state[base_key] = raw_s
        st.session_state[last_key] = raw_s
        st.session_state[done_key] = (raw_s, raw_n)


    def sync_from_num():
        raw_n = _clamp_step(st.session_state[num_key], min_val, max_val, step_val)
        raw_s = (
            _clamp_step(st.session_state[slider_key], min_val, max_val, step_val)
            if slider_key in st.session_state
            else raw_n
        )
        if st.session_state.get(done_key) == (raw_s, raw_n):
            return
        prev_bs = st.session_state.get(b_slider_key, raw_s)
        pending_s = st.session_state.get(pending_s_key, set())
        if abs(raw_s - prev_bs) > 1e-9 and raw_s not in pending_s:
            st.session_state[b_num_key] = raw_n
            return
        st.session_state[b_num_key] = raw_n
        st.session_state[b_slider_key] = raw_s
        pend_s = set(pending_s)
        pend_s.update((raw_s, raw_n))
        st.session_state[pending_s_key] = pend_s
        st.session_state[pending_n_key] = set()
        st.session_state[base_key] = raw_n
        st.session_state[last_key] = raw_n
        st.session_state[done_key] = (raw_s, raw_n)


    st.markdown(label)
    c1, c2 = st.columns([1.5, 1])
    with c1:
        st.slider(label, min_value=float(min_val), max_value=float(max_val), step=float(step_val), key=slider_key,
                  on_change=sync_from_slider, label_visibility="collapsed", disabled=is_disabled, format=number_format)
    with c2:
        st.number_input(label, min_value=float(min_val), max_value=float(max_val), step=float(step_val), key=num_key,
                        on_change=sync_from_num, label_visibility="collapsed", disabled=is_disabled, format=number_format)


col1, col2, col3, col4 = st.columns([1, 1, 1, 1])

with col1:
    st.subheader(r"Incident Wave")
    st.write(r"$\mathbf{E} = \begin{pmatrix} E_x \\ E_y e^{i\varphi} \end{pmatrix}$")
    create_synced_input(r"Amplitude $E_x$", 0.0, 1.0, 0.001, "E_x_amp")
    st.write(fr"$E_y=$ {E_y_amp:.3f}")
    create_synced_input(r"Relative Phase $\varphi$ ($\times\pi$ rad)", 0.0, 2.0, 0.125, "phase_relative_pi")

with col2:
    if st.session_state.show_toggles or st.session_state.insert_wp:
        st.subheader("Wave Plate (WP)")
        if st.session_state.show_toggles:
            wp_disabled = "insert_wp" in st.session_state.get("disable_keys", [])
            st.checkbox("Insert Wave Plate", key="insert_wp", disabled=wp_disabled, on_change=save_browser_progress)
        if st.session_state.insert_wp:
            create_synced_input(r"WP Fast Axis Angle $\Delta$ (Degrees)", 0.0, 180.0, 0.5, "wp_angle_deg")
            create_synced_input(r"WP Retardance $\Gamma$ ($\times \pi$ rad)", 0.0, 2.0, 0.125, "retardance_pi")
        elif st.session_state.show_toggles:
            st.write("Removed. Vacuum propagation.")

with col3:
    if st.session_state.show_toggles or st.session_state.insert_pol:
        st.subheader("Linear Polarizer")
        if st.session_state.show_toggles:
            pol_disabled = "insert_pol" in st.session_state.get("disable_keys", [])
            st.checkbox("Insert Polarizer", key="insert_pol", disabled=pol_disabled, on_change=save_browser_progress)
        if st.session_state.insert_pol:
            create_synced_input(r"Transmission Axis $\theta$ (Degrees)", 0.0, 180.0, 1.0, "pol_angle_deg")
        elif st.session_state.show_toggles:
            st.write("Removed. Unobstructed beam.")

with col4:
    if st.session_state.show_toggles:
        st.subheader("Visualization Toggles")
        st.checkbox("Combined Wave (Green)", key="show_combined", on_change=save_browser_progress)
        st.checkbox(r"$E_x$", key="show_ex", on_change=save_browser_progress)
        st.checkbox(r"$E_y$", key="show_ey", on_change=save_browser_progress)
        st.checkbox("Show Optical Axes", key="show_axis", on_change=save_browser_progress)
        if sphere_allowed:
            st.checkbox("Show Poincaré Sphere(s)", key="show_poincare", on_change=save_browser_progress)

extinction_slot = st.empty()
if intensity_percent <= 1e-10:
    extinction_slot.info("No light is transmitted; an output polarization state is undefined.")
caption_slot = st.empty()
if st.session_state.show_poincare and st.session_state.insert_pol:
    caption_slot.caption("Schematic correction: the dotted connection joins the before/after states. It is not a physical trajectory or a projection through the sphere.")

# --- 5. VISUALIZATION ---
# Independent sizes: keep the Jones references at their original size.
JONES_LABEL_SIZE = 18
WP_LABEL_SIZE = 24
SPHERE_LABEL_SIZE = 18

spatial_title = f"Spatial Propagation"
has_two_spheres = st.session_state.insert_wp or st.session_state.insert_pol

if st.session_state.show_poincare:
    if has_two_spheres:
        incident_title = "Incident State<br>(with WP Operator)" if st.session_state.insert_wp else "Incident State"
        transmitted_title = "Transmitted State<br>(with Polarizer Operator)" if st.session_state.insert_pol else "Transmitted State"
        fig = make_subplots(
            rows=1, cols=3, specs=[[{"type": "scene"}, {"type": "scene"}, {"type": "scene"}]],
            column_widths=[0.24, 0.52, 0.24], horizontal_spacing=0.012,
            subplot_titles=(incident_title, spatial_title, transmitted_title),
        )
        sphere1_col, spatial_col, sphere2_col = 1, 2, 3
    else:
        fig = make_subplots(
            rows=1, cols=2, specs=[[{"type": "scene"}, {"type": "scene"}]],
            column_widths=[0.30, 0.70], horizontal_spacing=0.012,
            subplot_titles=("Polarization State", spatial_title),
        )
        sphere1_col, spatial_col = 1, 2
else:
    fig = make_subplots(rows=1, cols=1, specs=[[{"type": "scene"}]], subplot_titles=(spatial_title,))
    spatial_col = 1

# GHOST TRACE ARCHITECTURE: Always add traces, inject [None] if condition is false
ex_x, ex_y, ex_z = (z, Ex, zeros) if st.session_state.show_ex else ([None], [None], [None])
fig.add_trace(
    go.Scatter3d(x=ex_x, y=ex_y, z=ex_z, mode='lines', line=dict(color='blue', width=3), name='E<sub>x</sub>'), row=1,
    col=spatial_col)

ey_x, ey_y, ey_z = (z, zeros, Ey) if st.session_state.show_ey else ([None], [None], [None])
fig.add_trace(go.Scatter3d(x=ey_x, y=ey_y, z=ey_z, mode='lines', line=dict(color='red', width=3), name='E<sub>y</sub>'),
              row=1, col=spatial_col)

comb_x, comb_y, comb_z = (z, Ex, Ey) if st.session_state.show_combined else ([None], [None], [None])
fig.add_trace(
    go.Scatter3d(x=comb_x, y=comb_y, z=comb_z, mode='lines', line=dict(color='green', width=4), name='Combined'), row=1,
    col=spatial_col)


def draw_optical_element(z_in, z_out, color, name, is_volume=True):
    transverse = [-1.5, 1.5, 1.5, -1.5, -1.5]
    if is_volume:
        x_vol = [z_in, z_in, z_in, z_in, z_out, z_out, z_out, z_out]
        y_vol = [-1.5, 1.5, 1.5, -1.5, -1.5, 1.5, 1.5, -1.5]
        z_vol = [-1.5, -1.5, 1.5, 1.5, -1.5, -1.5, 1.5, 1.5]
        i_idx, j_idx, k_idx = [0, 0, 4, 4, 0, 0, 3, 3, 0, 0, 1, 1], [1, 2, 5, 6, 1, 5, 2, 6, 3, 7, 2, 6], [2, 3, 6, 7,
                                                                                                           5, 4, 6, 7,
                                                                                                           7, 4, 6, 5]
        fig.add_trace(
            go.Mesh3d(x=x_vol, y=y_vol, z=z_vol, i=i_idx, j=j_idx, k=k_idx, color=color, opacity=0.05, name=name),
            row=1, col=spatial_col)
        fig.add_trace(go.Scatter3d(x=[z_in] * 5, y=transverse,
                                   z=[transverse[1], transverse[1], transverse[0], transverse[0], transverse[1]],
                                   mode='lines', line=dict(color='lightblue', width=2), showlegend=False), row=1,
                      col=spatial_col)
        fig.add_trace(go.Scatter3d(x=[z_out] * 5, y=transverse,
                                   z=[transverse[1], transverse[1], transverse[0], transverse[0], transverse[1]],
                                   mode='lines', line=dict(color='lightblue', width=2), showlegend=False), row=1,
                      col=spatial_col)
    else:
        x_vol, y_vol, z_vol = [z_in] * 4, [-1.5, 1.5, 1.5, -1.5], [-1.5, -1.5, 1.5, 1.5]
        fig.add_trace(
            go.Mesh3d(x=x_vol, y=y_vol, z=z_vol, i=[0, 0], j=[1, 2], k=[2, 3], color=color, opacity=0.2, name=name),
            row=1, col=spatial_col)
        fig.add_trace(go.Scatter3d(x=[z_in] * 5, y=transverse,
                                   z=[transverse[1], transverse[1], transverse[0], transverse[0], transverse[1]],
                                   mode='lines', line=dict(color=color, width=3), showlegend=False), row=1,
                      col=spatial_col)


if st.session_state.insert_wp:
    draw_optical_element(z_wp_in, z_wp_out, 'lightblue', 'Wave Plate', True)

    # WP Fast Axis Line
    fa_x, fa_y = ([-1.5 * np.cos(wp_angle), 1.5 * np.cos(wp_angle)],
                  [-1.5 * np.sin(wp_angle), 1.5 * np.sin(wp_angle)]) if st.session_state.show_axis else ([None, None],
                                                                                                         [None, None])
    fig.add_trace(
        go.Scatter3d(x=[z_wp_in, z_wp_in] if fa_x[0] is not None else [None, None], y=fa_x, z=fa_y, mode='lines',
                     line=dict(color='orange', width=5, dash='dash'), name='Fast Axis'), row=1, col=spatial_col)

    # WP Cone
    c_x, c_y, c_z, c_u, c_v, c_w = ([z_wp_in], [fa_x[1]], [fa_y[1]], [0], [np.cos(wp_angle)],
                                    [np.sin(wp_angle)]) if st.session_state.show_axis else ([None], [None], [None],
                                                                                            [None], [None], [None])
    fig.add_trace(
        go.Cone(x=c_x, y=c_y, z=c_z, u=c_u, v=c_v, w=c_w, colorscale=[[0, 'orange'], [1, 'orange']], showscale=False,
                sizemode="absolute", sizeref=0.3, anchor="tail", hoverinfo='skip', showlegend=False), row=1,
        col=spatial_col)

    # WP Dash Dot Axis
    da_x, da_y, da_z = ([z_wp_in, z_wp_in], [0, 1.5], [0, 0]) if st.session_state.show_axis else ([None, None],
                                                                                                  [None, None],
                                                                                                  [None, None])
    fig.add_trace(go.Scatter3d(x=da_x, y=da_y, z=da_z, mode='lines', line=dict(color='gray', dash='dot', width=2),
                               hoverinfo='skip', showlegend=False), row=1, col=spatial_col)

    # WP physical arc
    arc_cond = wp_angle > 0.01 and st.session_state.show_axis
    arc_t = np.linspace(0, wp_angle, 20) if arc_cond else []
    arc_r = 0.6
    arc_x, arc_y, arc_z = ([z_wp_in] * 20, arc_r * np.cos(arc_t), arc_r * np.sin(arc_t)) if arc_cond else ([None],
                                                                                                           [None],
                                                                                                           [None])
    txt_x, txt_y, txt_z, txt_v = ([z_wp_in], [(arc_r + 0.08) * np.cos(wp_angle / 2)],
                                  [(arc_r + 0.08) * np.sin(wp_angle / 2)], ['Δ']) if arc_cond else ([None], [None],
                                                                                                   [None], [''])
    fig.add_trace(
        go.Scatter3d(x=arc_x, y=arc_y, z=arc_z, mode='lines', line=dict(color='orange', width=2), hoverinfo='skip',
                     showlegend=False), row=1, col=spatial_col)
    fig.add_trace(
        go.Scatter3d(x=txt_x, y=txt_y, z=txt_z, mode='text', text=txt_v, textposition='middle center', textfont=dict(color='orange', size=WP_LABEL_SIZE),
                     hoverinfo='skip', showlegend=False), row=1, col=spatial_col)

if st.session_state.insert_pol:
    draw_optical_element(z_pol, z_pol, 'cyan', 'Polarizer', False)

    # Pol Fast Axis Line
    ta_x, ta_y = ([-1.5 * np.cos(pol_angle), 1.5 * np.cos(pol_angle)],
                  [-1.5 * np.sin(pol_angle), 1.5 * np.sin(pol_angle)]) if st.session_state.show_axis else ([None, None],
                                                                                                           [None, None])
    fig.add_trace(go.Scatter3d(x=[z_pol, z_pol] if ta_x[0] is not None else [None, None], y=ta_x, z=ta_y, mode='lines',
                               line=dict(color='cyan', width=5), name='Transmission Axis'), row=1, col=spatial_col)

    # Pol Dash Dot Axis
    da_x, da_y, da_z = ([z_pol, z_pol], [0, 1.5], [0, 0]) if st.session_state.show_axis else ([None, None],
                                                                                              [None, None],
                                                                                              [None, None])
    fig.add_trace(go.Scatter3d(x=da_x, y=da_y, z=da_z, mode='lines', line=dict(color='gray', dash='dot', width=2),
                               hoverinfo='skip', showlegend=False), row=1, col=spatial_col)

    # Pol physical arc
    arc_cond = pol_angle > 0.01 and st.session_state.show_axis
    arc_t = np.linspace(0, pol_angle, 20) if arc_cond else []
    arc_r = 0.6
    arc_x, arc_y, arc_z = ([z_pol] * 20, arc_r * np.cos(arc_t), arc_r * np.sin(arc_t)) if arc_cond else ([None], [None],
                                                                                                         [None])
    txt_x, txt_y, txt_z, txt_v = ([z_pol], [(arc_r + 0.2) * np.cos(pol_angle / 2)],
                                  [(arc_r + 0.2) * np.sin(pol_angle / 2)], ['θ']) if arc_cond else ([None], [None],
                                                                                                    [None], [''])
    fig.add_trace(
        go.Scatter3d(x=arc_x, y=arc_y, z=arc_z, mode='lines', line=dict(color='cyan', width=2), hoverinfo='skip',
                     showlegend=False), row=1, col=spatial_col)
    fig.add_trace(go.Scatter3d(x=txt_x, y=txt_y, z=txt_z, mode='text', text=txt_v, textposition='middle center', textfont=dict(color='cyan', size=WP_LABEL_SIZE),
                               hoverinfo='skip', showlegend=False), row=1, col=spatial_col)

# Combined Projection
z_final = z_pol if st.session_state.insert_pol else z_wp_out
comb_x_proj, comb_y_proj, comb_z_proj = ([z_end] * len(z[z >= z_final]), Ex[z >= z_final],
                                         Ey[z >= z_final]) if st.session_state.show_combined else ([None], [None],
                                                                                                   [None])
fig.add_trace(
    go.Scatter3d(x=comb_x_proj, y=comb_y_proj, z=comb_z_proj, mode='lines', line=dict(color='magenta', width=3),
                 name='Projection'), row=1, col=spatial_col)

def add_state_arrow(fig, row, col, stokes_vec, color, name, visible=True):
    """Draw a Stokes-state shaft and cone; retain empty traces when hidden."""
    vector = np.asarray(stokes_vec, dtype=float)
    norm = np.linalg.norm(vector)
    visible = visible and np.isfinite(vector).all() and norm > 1e-10

    if visible:
        x, y, z = vector
        ux, uy, uz = vector / norm
        shaft = dict(x=[0, x], y=[0, y], z=[0, z])
        tip = dict(x=[x], y=[y], z=[z], u=[ux], v=[uy], w=[uz])
    else:
        shaft = dict(x=[None], y=[None], z=[None])
        tip = dict(
            x=[None], y=[None], z=[None],
            u=[None], v=[None], w=[None],
        )

    fig.add_trace(
        go.Scatter3d(
            **shaft, mode="lines", line=dict(color=color, width=5),
            name=name, hoverinfo="skip", showlegend=False,
        ),
        row=row, col=col,
    )
    fig.add_trace(
        go.Cone(
            **tip, colorscale=[[0, color], [1, color]], showscale=False,
            sizemode="absolute", sizeref=0.15, anchor="tip",
            name=name, hoverinfo="skip", showlegend=False,
        ),
        row=row, col=col,
    )


if st.session_state.show_poincare:
    def add_poincare_sphere(fig, row, col, stokes_vec, name_prefix, state_color="green"):
        u, v = np.mgrid[0:2 * np.pi:30j, 0:np.pi:15j]
        fig.add_trace(
            go.Surface(x=np.cos(u) * np.sin(v), y=np.sin(u) * np.sin(v), z=np.cos(v), colorscale='Greys', opacity=0.1,
                       showscale=False, hoverinfo='skip'), row=row, col=col)
        fig.add_trace(go.Scatter3d(x=[-1.15, 1.15, None, 0, 0, None, 0, 0], y=[0, 0, None, -1.15, 1.15, None, 0, 0],
                                   z=[0, 0, None, 0, 0, None, -1.15, 1.15], mode='lines',
                                   line=dict(color='lightgray', width=2, dash='dot'), hoverinfo='skip',
                                   showlegend=False), row=row, col=col)

        cone_args = dict(colorscale=[[0, 'lightgray'], [1, 'lightgray']], showscale=False, sizemode="absolute",
                         sizeref=0.1, anchor="tail", hoverinfo='skip', showlegend=False)
        fig.add_trace(go.Cone(x=[1.15], y=[0], z=[0], u=[1], v=[0], w=[0], **cone_args), row=row, col=col)
        fig.add_trace(go.Cone(x=[0], y=[1.15], z=[0], u=[0], v=[1], w=[0], **cone_args), row=row, col=col)
        fig.add_trace(go.Cone(x=[0], y=[0], z=[1.15], u=[0], v=[0], w=[1], **cone_args), row=row, col=col)

        eq_t = np.linspace(0, 2 * np.pi, 100)
        fig.add_trace(go.Scatter3d(x=np.cos(eq_t), y=np.sin(eq_t), z=np.zeros_like(eq_t), mode='lines',
                                   line=dict(color='gray', width=2, dash='dot'), hoverinfo='skip', showlegend=False),
                      row=row, col=col)

        ref_labels = ['<b>J</b><sub>H</sub> ↔', '<b>J</b><sub>V</sub> ↕', '<b>J</b><sub>D</sub> ⤢',
                      '<b>J</b><sub>A</sub> ⤡', '<b>J</b><sub>R</sub> ↻', '<b>J</b><sub>L</sub> ↺']
        # Keep the reference states on the sphere, inside the scene's ±1.2 limits.
        ref_x, ref_y, ref_z = [1, -1, 0, 0, 0, 0], [0, 0, 1, -1, 0, 0], [0, 0, 0, 0, 1, -1]
        fig.add_trace(go.Scatter3d(x=ref_x, y=ref_y, z=ref_z, mode='markers+text', marker=dict(color='gray', size=3),
                                   text=ref_labels, textposition='bottom center', textfont=dict(size=JONES_LABEL_SIZE),
                                   meta=dict(role='jones_reference_labels'),
                                   hoverinfo='skip', showlegend=False), row=row, col=col)

        add_state_arrow(
            fig, row=row, col=col, stokes_vec=stokes_vec,
            color=state_color, name=name_prefix,
        )


    if has_two_spheres:
        add_poincare_sphere(fig, row=1, col=sphere1_col, stokes_vec=S_in, name_prefix="Incident")
        # S_out is the wave-plate output, i.e. the state BEFORE the polarizer.
        add_poincare_sphere(
            fig, row=1, col=sphere2_col, stokes_vec=S_out,
            name_prefix="Before polarizer" if st.session_state.insert_pol else "Transmitted",
            state_color="#555555" if st.session_state.insert_pol else "green",
        )

        if st.session_state.insert_wp:
            n_x, n_y = np.cos(2 * wp_angle), np.sin(2 * wp_angle)
            fig.add_trace(go.Scatter3d(x=[-n_x * 1.15, n_x * 1.15], y=[-n_y * 1.15, n_y * 1.15], z=[0, 0], mode='lines',
                                       line=dict(color='orange', width=4, dash='dash'), hoverinfo='skip',
                                       showlegend=False), row=1, col=sphere1_col)
            fig.add_trace(go.Cone(x=[n_x * 1.15], y=[n_y * 1.15], z=[0], u=[n_x], v=[n_y], w=[0],
                                  colorscale=[[0, 'orange'], [1, 'orange']], showscale=False, sizemode="absolute",
                                  sizeref=0.15, anchor="tail", hoverinfo='skip', showlegend=False), row=1,
                          col=sphere1_col)

            # WP Arc Poincare
            arc_cond = wp_angle > 0.01
            arc_t2 = np.linspace(0, 2 * wp_angle, 30) if arc_cond else []
            arc_r2 = 0.6
            a_x, a_y, a_z = (arc_r2 * np.cos(arc_t2), arc_r2 * np.sin(arc_t2), np.zeros_like(arc_t2)) if arc_cond else (
                [None], [None], [None])
            t_x, t_y, t_z, t_v = ([(arc_r2 + 0.08) * np.cos(wp_angle)], [(arc_r2 + 0.08) * np.sin(wp_angle)], [0],
                                  ['2Δ']) if arc_cond else ([None], [None], [None], [''])
            fig.add_trace(
                go.Scatter3d(x=a_x, y=a_y, z=a_z, mode='lines', line=dict(color='orange', width=3), hoverinfo='skip',
                             showlegend=False), row=1, col=sphere1_col)
            fig.add_trace(
                go.Scatter3d(x=t_x, y=t_y, z=t_z, mode='text', text=t_v, textposition='middle center', textfont=dict(color='orange', size=SPHERE_LABEL_SIZE),
                             hoverinfo='skip', showlegend=False), row=1, col=sphere1_col)

            # Retardance Arc Poincare
            ret_cond = retardance > 0
            center = np.array([n_x, n_y, 0]) * 1.15
            e1, e2 = np.array([-n_y, n_x, 0]), np.array([0, 0, 1])
            arc_t = np.linspace(0, retardance, 40) if ret_cond else []
            radius = 0.25
            r_x, r_y, r_z = (center[0] + radius * (np.cos(arc_t) * e1[0] + np.sin(arc_t) * e2[0]),
                             center[1] + radius * (np.cos(arc_t) * e1[1] + np.sin(arc_t) * e2[1]),
                             center[2] + radius * (np.cos(arc_t) * e1[2] + np.sin(arc_t) * e2[2])) if ret_cond else (
                [None], [None], [None])
            u_dir, v_dir, w_dir = (radius * (-np.sin(retardance) * e1[0] + np.cos(retardance) * e2[0]),
                                   radius * (-np.sin(retardance) * e1[1] + np.cos(retardance) * e2[1]), radius * (
                                               -np.sin(retardance) * e1[2] + np.cos(retardance) * e2[
                                           2])) if ret_cond else (0, 0, 0)
            c_x, c_y, c_z, c_u, c_v, c_w = ([r_x[-1]], [r_y[-1]], [r_z[-1]], [u_dir], [v_dir],
                                            [w_dir]) if ret_cond else ([None], [None], [None], [None], [None], [None])
            t_x, t_y, t_z, t_v = ([r_x[-1]], [r_y[-1]], [r_z[-1]],
                                  [f"Γ = {st.session_state.retardance_pi:.2f}π"]) if ret_cond else ([None], [None],
                                                                                                    [None], [''])

            fig.add_trace(go.Scatter3d(x=r_x, y=r_y, z=r_z, mode='lines', line=dict(color='darkorange', width=4),
                                       hoverinfo='skip', showlegend=False), row=1, col=sphere1_col)
            fig.add_trace(
                go.Cone(x=c_x, y=c_y, z=c_z, u=c_u, v=c_v, w=c_w, colorscale=[[0, 'darkorange'], [1, 'darkorange']],
                        showscale=False, sizemode="absolute", sizeref=0.1, anchor="tail", hoverinfo='skip',
                        showlegend=False), row=1, col=sphere1_col)
            fig.add_trace(go.Scatter3d(x=t_x, y=t_y, z=t_z, mode='text', text=t_v, textposition='top center',
                                       textfont=dict(color='darkorange', size=SPHERE_LABEL_SIZE), hoverinfo='skip', showlegend=False),
                          row=1, col=sphere1_col)

        if st.session_state.insert_pol:
            # For an ideal linear polarizer, the normalized transmitted state
            # lies on its transmission axis. At extinction it is undefined.
            add_state_arrow(
                fig, row=1, col=sphere2_col, stokes_vec=S_pol_axis,
                color="green", name="After polarizer",
                visible=intensity_percent > 1e-10,
            )
            fig.add_trace(go.Scatter3d(x=[S_pol_axis[0]], y=[S_pol_axis[1]], z=[S_pol_axis[2]], mode='text',
                                       visible=intensity_percent > 1e-10, text=[f"Pol ({intensity_percent:.2f}%)<br>"], textposition='top center',
                                       textfont=dict(size=SPHERE_LABEL_SIZE), meta=dict(role='themed_3d_label'), hoverinfo='skip', showlegend=False), row=1,
                          col=sphere2_col)
            fig.add_trace(
                go.Scatter3d(x=[S_out[0], S_pol_axis[0]], y=[S_out[1], S_pol_axis[1]], z=[S_out[2], S_pol_axis[2]],
                             mode='lines', visible=intensity_percent > 1e-10, name='Schematic connection', line=dict(color='gray', width=2, dash='dot'),
                             hoverinfo='skip', showlegend=False), row=1, col=sphere2_col)

            # Pol Arc Poincare
            arc_cond = pol_angle > 0.01
            arc_t2 = np.linspace(0, 2 * pol_angle, 30) if arc_cond else []
            arc_r2 = 0.6
            a_x, a_y, a_z = (arc_r2 * np.cos(arc_t2), arc_r2 * np.sin(arc_t2), np.zeros_like(arc_t2)) if arc_cond else (
                [None], [None], [None])
            t_x, t_y, t_z, t_v = ([(arc_r2 + 0.2) * np.cos(pol_angle)], [(arc_r2 + 0.2) * np.sin(pol_angle)], [0],
                                  ['2θ']) if arc_cond else ([None], [None], [None], [''])
            fig.add_trace(
                go.Scatter3d(x=a_x, y=a_y, z=a_z, mode='lines', line=dict(color='cyan', width=3), hoverinfo='skip',
                             showlegend=False), row=1, col=sphere2_col)
            fig.add_trace(go.Scatter3d(x=t_x, y=t_y, z=t_z, mode='text', text=t_v, textposition='middle center', textfont=dict(color='cyan', size=SPHERE_LABEL_SIZE),
                                       hoverinfo='skip', showlegend=False), row=1, col=sphere2_col)

    else:
        add_poincare_sphere(fig, row=1, col=sphere1_col, stokes_vec=S_in, name_prefix="Incident")

# --- Global Layout Formatting ---

# Change the revision only when cameras should reset (on a new step).
current_step_id = (
    f"{st.session_state.current_challenge}:"
    f"{st.session_state.current_step}:{st.session_state.get('view_reset', 0)}"
)

scene_spatial_config = dict(
    xaxis=dict(title='Propagation (z)', range=[z_start, z_end]),
    yaxis=dict(title='E<sub>x</sub>', range=[-1.5, 1.5]),
    zaxis=dict(title='E<sub>y</sub>', range=[-1.5, 1.5]),
    aspectratio=dict(x=4 if st.session_state.insert_pol else 3, y=1, z=1),
    uirevision=current_step_id
)

scene_poincare_config = dict(
    xaxis=dict(title='', range=[-1.2, 1.2], showticklabels=False, showgrid=False, zeroline=False),
    yaxis=dict(title='', range=[-1.2, 1.2], showticklabels=False, showgrid=False, zeroline=False),
    zaxis=dict(title='', range=[-1.2, 1.2], showticklabels=False, showgrid=False, zeroline=False),
    aspectratio=dict(x=1, y=1, z=1),
    uirevision=current_step_id
)

# Stable default cameras; the component restores user cameras within each step.

scene_spatial_config["camera"] = dict(
    eye=dict(x=1.08, y=-3.4, z=1.08)
)
scene_poincare_config["camera"] = dict(
    eye=dict(x=1.68, y=1.68, z=1.68)
)

for annotation in fig['layout']['annotations']:
    annotation['yshift'] = -100

layout_args = dict(
    height=700 if st.session_state.show_poincare else 500,
    margin=dict(l=10, r=10, b=55, t=40),
    legend=dict(orientation="h", x=0.5, xanchor="center", y=-0.04, yanchor="top"),
    uirevision=current_step_id
)

if st.session_state.show_poincare:
    if has_two_spheres:
        layout_args['scene'] = scene_poincare_config
        layout_args['scene2'] = scene_spatial_config
        layout_args['scene3'] = scene_poincare_config
    else:
        layout_args['scene'] = scene_poincare_config
        layout_args['scene2'] = scene_spatial_config
else:
    layout_args['scene'] = scene_spatial_config

fig.update_layout(**layout_args)

plot_config = {
    'toImageButtonOptions': {'format': 'png', 'filename': 'polarization_state', 'height': 1080, 'width': 1920,
                             'scale': 2},
    'displayModeBar': True,
    'displaylogo': False
}

# Store cameras by physical role, even if subplot numbering changes.
if st.session_state.show_poincare:
    scene_roles = {"scene": "incident", "scene2": "spatial"}
    if has_two_spheres:
        scene_roles["scene3"] = "transmitted"
else:
    scene_roles = {"scene": "spatial"}

show_camera_preserving_plot(fig, plot_config, scene_roles, current_step_id)

if st.session_state.insert_pol:
    _, intensity_column = st.columns([3, 1])
    with intensity_column:
        st.metric("Transmitted intensity (% of incident)", f"{intensity_percent:.2f}%")

# --- 6. NAVIGATION, HINT, & EXPLANATION BOXES (BOTTOM) ---

if st.session_state.show_hint and "hint" in step_data:
    processed_hint = process_math(step_data.get("hint", ""))
    st.markdown(
        f"<div style='background-color: #e8f5e9; color: black; padding: 15px; border-radius: 8px; font-size: 15px; border: 2px solid #4caf50; margin-bottom: 15px;'><b>💡 Hint:</b> {processed_hint}</div>",
        unsafe_allow_html=True)

if target_met and "explanation" in step_data and step_data["explanation"]:
    feedback_title = {"shown": "Example solution shown", "review": "Solved example for review"}.get(st.session_state.get("solution_origin"), "Target reached")
    processed_explanation = process_math(step_data.get("explanation", ""))
    st.markdown(
        f"<div style='background-color: #e3f2fd; color: black; padding: 20px; border-radius: 8px; font-size: 16px; border: 2px solid #2196f3; margin-bottom: 15px;'><div style='line-height: 1.6;'>🎓 <b>{feedback_title}. </b> {processed_explanation}</div></div>",
        unsafe_allow_html=True)

navigation_widths = [1.2, 1, 1, 1, 1.2]
nav_back, nav_reset, nav_hint, nav_next, nav_solve = st.columns(navigation_widths, gap="small")
with nav_back:
    st.button("⬅️ Back one Page", on_click=back_step, disabled=st.session_state.current_step == 0,
              help="Open the previous page with its example solution applied.", use_container_width=True)
with nav_reset:
    st.button("🔄 Reset Page", on_click=reset_challenge,
              help="Restore this page's starting settings and camera.", use_container_width=True)

if not is_last_step:
    with nav_hint:
        if "hint" in step_data:
            btn_text = "💡 Hide Hint" if st.session_state.show_hint else "💡 Show Hint"
            st.button(btn_text, on_click=toggle_hint, use_container_width=True)

    with nav_next:
        st.button("👣 Next Step ➔", disabled=not target_met, on_click=next_step, use_container_width=True)

    with nav_solve:
        if "solution" in step_data:
            st.button("✅ Show Solution", on_click=solve_challenge, use_container_width=True)

# --- ROUTING BUTTON LOGIC ---
if is_last_step and st.session_state.current_challenge != "Free Play":
    st.divider()
    st.markdown("### 🎓 Unit Complete")

    pid = st.session_state.study_code
    journey = st.session_state.assigned_journey

    if pid:
        st.markdown("Please click the button below to return to the survey and complete the final questions.")
        return_params = {
            "pid": pid,
            "journey": journey,
            "lang": st.session_state.survey_language,
            "appletcomplete": "1",
        }
        return_url = POST_SURVEY_URL + "?" + urlencode(return_params)
        st.link_button("🚀 Return to Post-Test Survey", return_url, type="primary", use_container_width=True)
    else:
        st.markdown("You can continue exploring the applet or close this page whenever you are finished.")

with st.expander("📖 Glossary"):
    st.markdown(glossary_for_step(st.session_state.current_step, step_solved=target_met))
    if sphere_allowed and st.session_state.current_step >= 2:
        st.markdown(SPHERE_GLOSSARY)


save_browser_progress()


if st.session_state.pop("scroll_to_top", False):
    # Different HTML for every navigation, so the script runs again.
    scroll_token = uuid.uuid4().hex

    with scroll_slot:
        components.html(
            """
            <script>
            // Navigation token: __TOKEN__

            (() => {
                let doc;

                try {
                    doc = window.parent.document;
                } catch (error) {
                    console.warn(
                        "Cannot access the Streamlit page for scrolling.",
                        error
                    );
                    return;
                }

                function scrollToTop() {
                    const anchor = doc.getElementById(
                        "polarization-page-top"
                    );
                    if (!anchor) return;

                    // Find the actual scrolling ancestors instead of
                    // depending on Streamlit's internal CSS selectors.
                    let element = anchor.parentElement;

                    while (element) {
                        const style = doc.defaultView.getComputedStyle(element);

                        if (
                            /(auto|scroll|overlay)/.test(style.overflowY) &&
                            element.scrollHeight > element.clientHeight
                        ) {
                            element.scrollTo({
                                top: 0,
                                behavior: "instant"
                            });
                        }

                        element = element.parentElement;
                    }

                    doc.scrollingElement?.scrollTo({
                        top: 0,
                        behavior: "instant"
                    });
                }

                // Allow the rerender and browser layout to settle.
                requestAnimationFrame(() => {
                    requestAnimationFrame(scrollToTop);
                });

                [150, 400, 800].forEach(delay => {
                    setTimeout(scrollToTop, delay);
                });
            })();
            </script>
            """.replace("__TOKEN__", scroll_token),
            height=0,
        )
