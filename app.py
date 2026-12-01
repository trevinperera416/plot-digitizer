import base64
import csv
from dataclasses import asdict, dataclass, field
from io import BytesIO, StringIO
from math import isfinite
from pathlib import Path

import streamlit as st
from PIL import Image, ImageOps

from plot_digitizer.calibration import Calibration, Pixel


UI = Path(__file__).resolve().parent / "ui"
STEPS = ("Upload", "Calibrate", "Digitize", "Export")
IMAGE_EXTENSIONS = ("png", "jpg", "jpeg", "bmp", "tif", "tiff")
IMAGE_FORMATS = ("PNG", "JPEG", "BMP", "TIFF")
REFERENCE_PROMPTS = (
    "Point 1 of 4 — Select the first labeled value directly on the horizontal X-axis.",
    "Point 2 of 4 — Select the final labeled value directly on the horizontal X-axis.",
    "Point 3 of 4 — Select the first labeled value directly on the vertical Y-axis.",
    "Point 4 of 4 — Select the final labeled value directly on the vertical Y-axis.",
)
CALIBRATION_GUIDE = """
    <figure class="calibration-guide">
      <div class="guide-plot" role="img"
           aria-label="Example graph. Amber rings mark X-axis ticks at 10 and 40, and Y-axis ticks at 5 and 20.">
        <span class="guide-axis horizontal" aria-hidden="true"><span>X</span></span>
        <span class="guide-axis vertical" aria-hidden="true">Y</span>
        <span class="guide-tick x-tick" style="left: 45%" aria-hidden="true"><span>10</span></span>
        <span class="guide-tick x-tick" style="left: 78%" aria-hidden="true"><span>40</span></span>
        <span class="guide-tick y-tick" style="top: 57%" aria-hidden="true"><span>5</span></span>
        <span class="guide-tick y-tick" style="top: 29%" aria-hidden="true"><span>20</span></span>
      </div>
      <figcaption>Example click locations</figcaption>
    </figure>
"""

st.set_page_config(page_title="Trevin's Plot Digitizer", page_icon="📊", layout="wide")
graph_component = st.components.v2.component(
    "plot_workspace",
    html="""
        <div class="plot-surface">
          <img alt="Uploaded graph" draggable="false">
          <div class="plot-markers" aria-hidden="true"></div>
        </div>
        <div class="plot-readout" hidden>
          <span>Cursor coordinates</span>
          <span>X <b class="cursor-x">—</b></span>
          <span>Y <b class="cursor-y">—</b></span>
        </div>
    """,
    css=(UI / "graph.css").read_text(encoding="utf-8"),
    js=(UI / "graph.js").read_text(encoding="utf-8"),
)


@dataclass
class DigitizerState:
    reference_pixels: list[Pixel] = field(default_factory=list)
    extracted_points: list[tuple[Pixel, Pixel]] = field(default_factory=list)
    calibration: Calibration | None = None
    exported: bool = False


@dataclass(frozen=True)
class GraphImage:
    source: str
    width: int
    height: int
    first_page_only: bool


@st.cache_data(max_entries=2)
def prepare_image(contents: bytes) -> tuple[str, int, int, bool]:
    with Image.open(BytesIO(contents), formats=IMAGE_FORMATS) as original:
        if Image.MAX_IMAGE_PIXELS and original.width * original.height > Image.MAX_IMAGE_PIXELS:
            raise Image.DecompressionBombError("Image exceeds the decoded pixel limit.")
        jpeg = original.format == "JPEG"
        first_page_only = original.format == "TIFF" and original.is_animated
        image = ImageOps.exif_transpose(original)
        if image.mode.startswith("I;16") or image.mode in ("I", "F"):
            image = image.convert("F")
            low, high = image.getextrema()
            if isfinite(low) and isfinite(high) and high > low:
                scale = 255 / (high - low)
                image = image.point(lambda value: (value - low) * scale)
        image = image.convert("RGB" if jpeg else "RGBA")
    encoded = BytesIO()
    image.save(encoded, format="JPEG" if jpeg else "PNG", **({"quality": 95} if jpeg else {}))
    mime = "jpeg" if jpeg else "png"
    source = f"data:image/{mime};base64,{base64.b64encode(encoded.getvalue()).decode('ascii')}"
    return source, image.width, image.height, first_page_only


def reset_calibration() -> None:
    st.session_state.digitizer = DigitizerState()
    st.session_state.graph_version = st.session_state.get("graph_version", 0) + 1


def undo_point() -> None:
    state = st.session_state.digitizer
    if state.extracted_points:
        state.extracted_points.pop()
        state.exported = False
    elif state.reference_pixels:
        state.reference_pixels.pop()
        state.calibration = None


def record_click(key: str, width: int, height: int) -> None:
    click = st.session_state.get(key, {}).get("pick")
    if click is None:
        return
    x, y = click["x"], click["y"]
    if not (0 <= x <= width and 0 <= y <= height):
        return
    state = st.session_state.digitizer
    pixel = (x, y)
    if state.calibration is not None:
        state.extracted_points.append((pixel, state.calibration.convert(pixel)))
        state.exported = False
    elif len(state.reference_pixels) < len(REFERENCE_PROMPTS):
        state.reference_pixels.append(pixel)


def csv_data(state: DigitizerState) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("Point", "X", "Y"))
    for number, (_, coordinates) in enumerate(state.extracted_points, start=1):
        writer.writerow((number, *coordinates))
    return output.getvalue()


def mark_exported() -> None:
    st.session_state.digitizer.exported = True


def render_header(state: DigitizerState, image_ready: bool) -> None:
    st.html("""
        <header class="brand">
          <div class="brand-lockup">
            <div class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></div>
            <div><h1>Trevin’s Plot Digitizer</h1><p>Extract numerical data from graph images</p></div>
          </div>
          <span class="brand-meta">LINEAR AXES</span>
        </header>
        <section class="digitization-intro" aria-labelledby="digitization-intro-title">
          <h2 id="digitization-intro-title">What is Plot Digitization?</h2>
          <p>Plot digitization allows you to convert an image of a graph into usable numerical data.
          By calibrating the X and Y axes, you can select points on the graph, obtain their estimated
          coordinates and export the results for further analysis.</p>
        </section>
    """)
    active = 0
    if image_ready:
        active = 1 if state.calibration is None else 2
    if state.exported:
        active = 3
    items = []
    for index, label in enumerate(STEPS):
        done = index < active or (index == 3 and state.exported)
        status = "done" if done else "active" if index == active else ""
        number = "✓" if done else f"{index + 1:02d}"
        current = ' aria-current="step"' if index == active else ""
        items.append(
            f'<li class="{status}"{current}><span class="step-index">{number}</span>'
            f'<span class="step-label">{label}</span></li>'
        )
    st.html(f'<ol class="steps" aria-label="Digitizing workflow">{"".join(items)}</ol>')


def tick_value(text: str, label: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"Enter a number for {label}, such as -2, 0.5, or 1e3.") from None
    if not isfinite(value):
        raise ValueError(f"Enter a finite number for {label}.")
    return value


def render_calibration(state: DigitizerState, version: int, image: GraphImage) -> None:
    picked = len(state.reference_pixels)
    calibrated = state.calibration is not None
    if calibrated:
        title = "Digitize your graph"
        description = "Click each data point you want to capture. The results update after every click."
        next_step = ""
    else:
        title = "Calibrate the axes"
        description = (
            "Click the short tick marks directly on the axes. Skip the printed numbers and plotted points. "
            "Nonzero starting values are fine on either axis."
        )
        if picked < len(REFERENCE_PROMPTS):
            next_step = REFERENCE_PROMPTS[picked]
        else:
            next_step = "Enter the tick values in the order you clicked them."
    message = f'<div class="pick-next" role="status">{next_step}</div>' if next_step else ""
    st.html(f'<section class="instruction"><h3>{title}</h3><p>{description}</p>{message}</section>')

    if not calibrated and picked < len(REFERENCE_PROMPTS):
        st.html(CALIBRATION_GUIDE)

    if picked == len(REFERENCE_PROMPTS) and not calibrated:
        with st.form(f"calibration_{version}"):
            x_column, y_column = st.columns(2)
            with x_column:
                x_first = st.text_input("First X value")
                x_second = st.text_input("Final X value")
            with y_column:
                y_first = st.text_input("First Y value")
                y_second = st.text_input("Final Y value")
            if st.form_submit_button("Calibrate axes", type="primary", width="stretch"):
                try:
                    values = (
                        tick_value(x_first, "First X value"),
                        tick_value(x_second, "Final X value"),
                        tick_value(y_first, "First Y value"),
                        tick_value(y_second, "Final Y value"),
                    )
                    calibration = Calibration.from_points(state.reference_pixels, values)
                    corners = ((0, 0), (image.width, 0), (0, image.height), (image.width, image.height))
                    if not all(isfinite(value) for corner in corners for value in calibration.convert(corner)):
                        raise ValueError("The tick values are too large for this image. Use smaller units, such as millions, and try again.")
                except ValueError as error:
                    st.error(str(error))
                else:
                    state.calibration = calibration
                    st.rerun()

    undo_label = "Undo data point" if state.extracted_points else "Undo reference point"
    st.button(undo_label, on_click=undo_point, disabled=picked == 0, width="stretch")
    st.button(
        "Reset calibration", on_click=reset_calibration, disabled=picked == 0,
        help="Clear all reference points and extracted data for this image.", width="stretch",
    )


def plot_fraction(value: float, low: float, high: float) -> float:
    if low == high:
        return 0.5
    span = high - low
    if isfinite(span):
        return (value - low) / span
    return (value / 2 - low / 2) / (high / 2 - low / 2)


def render_reconstruction(points: list[tuple[Pixel, Pixel]]) -> None:
    xs, ys = zip(*(coordinates for _, coordinates in points))
    x_low, x_high = min(xs), max(xs)
    y_low, y_high = min(ys), max(ys)
    x_ticks = (x_low,) if x_low == x_high else (x_low, x_high)
    y_ticks = (y_high,) if y_low == y_high else (y_high, y_low)
    x_labels = "".join(f"<span>{value:.8g}</span>" for value in x_ticks)
    y_labels = "".join(f"<span>{value:.8g}</span>" for value in y_ticks)
    dots = []
    for x, y in zip(xs, ys):
        left = 100 * plot_fraction(x, x_low, x_high)
        bottom = 100 * plot_fraction(y, y_low, y_high)
        dots.append(f'<span style="left:{left:.6f}%;bottom:{bottom:.6f}%" title="X {x:.8g}, Y {y:.8g}"></span>')
    st.html(f"""
        <div class="reconstruction" role="img" aria-label="Scatter plot of {len(points)} extracted points">
          <div class="reconstruction-y">{y_labels}</div>
          <div class="reconstruction-plot"><div class="reconstruction-dots">{"".join(dots)}</div></div>
          <div class="reconstruction-x">{x_labels}</div>
          <span class="reconstruction-x-title">X</span><span class="reconstruction-y-title">Y</span>
        </div>
    """)


def render_workspace(state: DigitizerState, image: GraphImage | None, show_markers: bool) -> None:
    st.html('<h2 class="panel-title">Graph workspace</h2>')
    if image is None:
        st.html("""
            <div class="workspace-empty">
              <div class="empty-label"><strong>No graph loaded</strong><span>Upload a graph to start placing reference points.</span></div>
            </div>
        """)
        return
    markers = []
    if show_markers:
        for number, (x, y) in enumerate(state.reference_pixels, start=1):
            markers.append({"x": x, "y": y, "label": str(number), "kind": "reference"})
        for (x, y), _ in state.extracted_points:
            markers.append({"x": x, "y": y, "label": "", "kind": "extracted"})
    graph_key = f"graph_{st.session_state.graph_version}"
    graph_component(
        data={
            "image": image.source, "width": image.width, "height": image.height, "markers": markers,
            "acceptingClicks": state.calibration is not None or len(state.reference_pixels) < len(REFERENCE_PROMPTS),
            "calibration": asdict(state.calibration) if state.calibration else None,
        },
        key=graph_key,
        on_pick_change=lambda: record_click(graph_key, image.width, image.height),
    )
    if show_markers:
        st.html('<div class="legend"><span><i class="ref"></i>Reference point</span><span><i></i>Extracted point</span></div>')
    if state.extracted_points:
        with st.expander("Reconstructed graph"):
            render_reconstruction(state.extracted_points)


def render_results(state: DigitizerState, image_ready: bool) -> None:
    st.html('<h2 class="panel-title">Results</h2>')
    status = "Calibrated" if state.calibration else f"{len(state.reference_pixels)} of 4 picked" if image_ready else "Awaiting image"
    status_class = "ready" if state.calibration else ""
    st.html(f"""
        <div class="summary">
          <div><span>Points</span><strong>{len(state.extracted_points)}</strong></div>
          <div><span>Calibration</span><strong class="{status_class}">{status}</strong></div>
        </div>
    """)
    if state.extracted_points:
        rows = []
        for number, (_, (x, y)) in enumerate(state.extracted_points, start=1):
            rows.append(f"<tr><td>{number}</td><td>{x:.3f}</td><td>{y:.3f}</td></tr>")
        st.html(
            '<div class="table-scroll" tabindex="0" role="region" aria-label="Extracted coordinates">'
            '<table class="coordinates"><thead><tr><th scope="col">Point</th>'
            '<th scope="col">X</th><th scope="col">Y</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
        )
    else:
        message = "Click the graph to add your first data point." if state.calibration else "Extracted coordinates will appear here."
        st.html(f'<div class="results-empty">{message}</div>')

    st.html("""
        <section class="instruction" aria-labelledby="export-title">
          <h3 id="export-title">Export your data.</h3>
          <p>Download your extracted X and Y coordinates as a CSV (Comma-Separated Values) file.
          This format allows you to open, edit and analyze your data in Microsoft Excel, Google Sheets or Python.</p>
        </section>
    """)
    if state.extracted_points:
        st.download_button(
            "Download CSV", csv_data(state), file_name="digitized-points.csv",
            mime="text/csv", on_click=mark_exported, type="primary", width="stretch",
            help="The CSV contains the full calculated precision.",
        )
        if state.exported:
            st.caption("CSV export requested. You can continue adding points.")
    else:
        st.button("Download CSV", disabled=True, width="stretch")


if "digitizer" not in st.session_state:
    reset_calibration()
st.html(UI / "dashboard.css")

with st.container(key="dashboard"):
    header = st.container()
    with st.container(key="workbench"):
        controls, workspace, results = st.columns(3)
    with controls, st.container(key="controls"):
        st.html('<h2 class="panel-title">Controls</h2>')
        uploaded_file = st.file_uploader(
            "Graph image · PNG, JPEG, BMP, TIFF", type=IMAGE_EXTENSIONS, on_change=reset_calibration,
        )
        image = None
        if uploaded_file is not None:
            try:
                image = GraphImage(*prepare_image(uploaded_file.getvalue()))
            except Image.DecompressionBombError:
                st.error("This image has too many pixels to open safely. Resize it and upload it again.")
            except (OSError, EOFError, SyntaxError, ValueError):
                st.error("Couldn’t read this image. It may be damaged or use an unsupported encoding. Re-save it as PNG and try again.")
        state = st.session_state.digitizer
        if image is None:
            st.caption("Upload a graph with two linear axes and readable tick labels.")
            show_markers = False
        else:
            dimensions = f"{image.width:,} × {image.height:,} px"
            st.caption(f"{dimensions} · TIFF page 1 only" if image.first_page_only else dimensions)
            render_calibration(state, st.session_state.graph_version, image)
            show_markers = st.toggle("Show graph markers", value=True, key="show_markers")
        with st.expander("Quick help"):
            st.markdown(
                "1. Upload a graph with two **linear axes** and readable ticks.\n"
                "2. Pick two widely spaced ticks on each axis, X first. Enter the numbers next to your clicks.\n"
                "3. Move the pointer over the image to check coordinates, then click to save. Open **Reconstructed graph** to review your points.\n"
                "4. Download the CSV. Use **Undo** to remove a click or **Reset calibration** to start over with the same image."
            )
    with header:
        render_header(state, image is not None)
    with workspace, st.container(key="workspace"):
        render_workspace(state, image, show_markers)
    with results, st.container(key="results"):
        render_results(state, image is not None)
    st.html('<footer class="course-footer">University of Waterloo <span>· NE111</span></footer>')
