import base64
from dataclasses import asdict, dataclass
from html import escape
from io import BytesIO
from math import isfinite, log10
from pathlib import Path

import streamlit as st
from PIL import Image, ImageOps

from plot_digitizer.calibration import Calibration, Pixel
from plot_digitizer.datasets import DigitizerState, Point, csv_data


UI = Path(__file__).resolve().parent / "ui"
STEPS = ("Upload", "Calibrate", "Digitize", "Export")
IMAGE_EXTENSIONS = ("png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff")
IMAGE_FORMATS = ("PNG", "JPEG", "GIF", "BMP", "TIFF")
AXIS_SCALES = ("Linear", "Logarithmic")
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
        <div class="plot-viewport"><div class="plot-stage"><div class="plot-surface">
          <img alt="Uploaded graph" draggable="false">
          <div class="plot-markers" aria-hidden="true"></div>
        </div></div></div>
        <div class="plot-readout" hidden>
          <span>Cursor coordinates</span>
          <span><span class="cursor-x-label">X</span> <b class="cursor-x">—</b></span>
          <span><span class="cursor-y-label">Y</span> <b class="cursor-y">—</b></span>
        </div>
    """,
    css=(UI / "graph.css").read_text(encoding="utf-8"),
    js=(UI / "graph.js").read_text(encoding="utf-8"),
)


table_component = st.components.v2.component(
    "coordinate_editor",
    html='<div class="coordinate-editor"></div>',
    css=(UI / "editor.css").read_text(encoding="utf-8"),
    js=(UI / "editor.js").read_text(encoding="utf-8"),
)


@dataclass(frozen=True)
class GraphImage:
    source: str
    width: int
    height: int
    note: str


@st.cache_data(max_entries=2)
def prepare_image(contents: bytes) -> tuple[str, int, int, str]:
    with Image.open(BytesIO(contents), formats=IMAGE_FORMATS) as original:
        if Image.MAX_IMAGE_PIXELS and original.width * original.height > Image.MAX_IMAGE_PIXELS:
            raise Image.DecompressionBombError("Image exceeds the decoded pixel limit.")
        jpeg = original.format == "JPEG"
        note = ""
        if original.format == "TIFF" and original.is_animated:
            note = "TIFF page 1 only"
        if original.format == "GIF" and original.is_animated:
            note = "GIF frame 1 only"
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
    return source, image.width, image.height, note


def reset_calibration() -> None:
    st.session_state.digitizer = DigitizerState()
    st.session_state.graph_version = st.session_state.get("graph_version", 0) + 1
    st.session_state.active_dataset = 1
    st.session_state.active_dataset_picker = 1
    st.session_state.graph_zoom = 1


def undo_point() -> None:
    state = st.session_state.digitizer
    dataset = state.datasets[st.session_state.active_dataset]
    state.edit_error = ""
    if dataset.points:
        dataset.points.pop()
        state.exported = False
    elif not state.point_count and state.reference_pixels:
        state.reference_pixels.pop()
        state.calibration = None


def record_click(key: str, width: int, height: int) -> None:
    if key != f"graph_{st.session_state.graph_version}":
        return
    click = st.session_state.get(key, {}).get("pick")
    if click is None:
        return
    x, y = click["x"], click["y"]
    if not (0 <= x <= width and 0 <= y <= height):
        return
    state = st.session_state.digitizer
    pixel = (x, y)
    if state.calibration is not None:
        dataset = state.datasets[st.session_state.active_dataset]
        dataset.points.append(Point(pixel, state.calibration.convert(pixel)))
        state.exported = False
        state.edit_error = ""
    elif len(state.reference_pixels) < len(REFERENCE_PROMPTS):
        state.reference_pixels.append(pixel)


def edit_point(key: str, dataset_id: int, image: GraphImage) -> None:
    if key != f"coordinates_{st.session_state.graph_version}_{dataset_id}":
        return
    edit = st.session_state.get(key, {}).get("edit")
    state = st.session_state.digitizer
    if edit is None or state.calibration is None or dataset_id not in state.datasets:
        return
    points = state.datasets[dataset_id].points
    index, axis = edit["row"], edit["axis"]
    if not isinstance(index, int) or not 0 <= index < len(points) or axis not in (0, 1):
        return
    try:
        updated = list(points[index].coordinates)
        updated[axis] = tick_value(edit["value"], "the edited coordinate")
        coordinates = (updated[0], updated[1])
        x, y = state.calibration.to_pixel(coordinates)
        tolerance = 1e-6
        if not (-tolerance <= x <= image.width + tolerance and -tolerance <= y <= image.height + tolerance):
            raise ValueError("That coordinate falls outside the uploaded image. Enter a point within the graph workspace.")
    except ValueError as error:
        state.edit_error = str(error)
        return
    pixel = (min(image.width, max(0.0, x)), min(image.height, max(0.0, y)))
    points[index] = Point(pixel, coordinates)
    state.edit_error = ""
    state.exported = False


def mark_exported() -> None:
    st.session_state.digitizer.exported = True


def mark_export_dirty() -> None:
    st.session_state.digitizer.exported = False


def render_header(state: DigitizerState, image_ready: bool) -> None:
    st.html("""
        <header class="brand">
          <div class="brand-lockup">
            <div class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></div>
            <div><h1>Trevin’s Plot Digitizer</h1><p>Extract numerical data from graph images</p></div>
          </div>
          <span class="brand-meta">LINEAR &amp; LOG AXES</span>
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


def render_axis_settings(state: DigitizerState) -> tuple[str, str]:
    with st.expander("Axis labels and scales"):
        x_label = st.text_input("X-axis label", "X", max_chars=60, key="x_label", on_change=mark_export_dirty)
        st.radio("X-axis scale", AXIS_SCALES, horizontal=True, key="x_scale", disabled=state.calibration is not None)
        y_label = st.text_input("Y-axis label", "Y", max_chars=60, key="y_label", on_change=mark_export_dirty)
        st.radio("Y-axis scale", AXIS_SCALES, horizontal=True, key="y_scale", disabled=state.calibration is not None)
        st.caption("Choose each axis scale before calibrating. For a semi-log graph, set just one axis to Logarithmic.")
    return x_label.strip() or "X", y_label.strip() or "Y"


def clear_dataset_feedback() -> None:
    state = st.session_state.digitizer
    state.edit_error = ""
    state.dataset_error = ""


def select_dataset() -> None:
    st.session_state.active_dataset = st.session_state.active_dataset_picker
    clear_dataset_feedback()


def change_dataset_name(*, create: bool) -> None:
    state = st.session_state.digitizer
    dataset_id = st.session_state.active_dataset
    clear_dataset_feedback()
    name = st.session_state.dataset_name.strip()
    if not name:
        state.dataset_error = "Enter a dataset name first."
        return
    if any(
        dataset.name.casefold() == name.casefold() and (create or other_id != dataset_id)
        for other_id, dataset in state.datasets.items()
    ):
        state.dataset_error = "That dataset name is already in use. Enter a different name."
        return
    if create:
        st.session_state.active_dataset = state.add_dataset(name)
        st.session_state.active_dataset_picker = st.session_state.active_dataset
    else:
        state.datasets[dataset_id].name = name
        state.exported = False
    st.session_state.dataset_name = ""


def delete_dataset() -> None:
    state = st.session_state.digitizer
    del state.datasets[st.session_state.active_dataset]
    st.session_state.active_dataset = (
        next(iter(state.datasets)) if state.datasets else state.add_dataset("Dataset 1")
    )
    st.session_state.active_dataset_picker = st.session_state.active_dataset
    state.exported = False
    clear_dataset_feedback()


def render_datasets(state: DigitizerState) -> None:
    options = list(state.datasets)
    if "active_dataset_picker" not in st.session_state:
        st.session_state.active_dataset_picker = st.session_state.active_dataset
    st.selectbox(
        "Active dataset", options, format_func=lambda item: state.datasets[item].name,
        key="active_dataset_picker", on_change=select_dataset,
    )
    with st.expander("Manage datasets"):
        with st.form("dataset_names"):
            st.text_input("Dataset name", key="dataset_name", max_chars=60)
            st.form_submit_button("Add dataset", on_click=change_dataset_name, kwargs={"create": True}, width="stretch")
            st.form_submit_button("Rename active dataset", on_click=change_dataset_name, kwargs={"create": False}, width="stretch")
        st.button("Delete active dataset", on_click=delete_dataset, help="Deletes this dataset and its points.", width="stretch")
        if state.dataset_error:
            st.error(state.dataset_error)


def render_calibration(state: DigitizerState, version: int, image: GraphImage) -> None:
    picked = len(state.reference_pixels)
    calibrated = state.calibration is not None
    if calibrated:
        title = "Digitize your graph"
        description = "Select a dataset, then click each data point you want to capture."
        next_step = ""
    else:
        title = "Calibrate the axes"
        description = (
            "Click the short tick marks directly on the axes. Skip the printed numbers and plotted points. "
            "Linear axes can start at any value. Logarithmic axes require positive tick values."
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
                    calibration = Calibration.from_points(
                        state.reference_pixels, values,
                        x_log=st.session_state.x_scale == "Logarithmic",
                        y_log=st.session_state.y_scale == "Logarithmic",
                    )
                    corners = ((0, 0), (image.width, 0), (0, image.height), (image.width, image.height))
                    for corner in corners:
                        x, y = calibration.convert(corner)
                        if not (isfinite(x) and isfinite(y)) or (calibration.x_log and x == 0) or (calibration.y_log and y == 0):
                            raise OverflowError
                except OverflowError:
                    st.error("The calibrated range is too wide for this image. Check the tick values and axis scales.")
                except ValueError as error:
                    st.error(str(error))
                else:
                    state.calibration = calibration
                    st.rerun()

    if calibrated:
        render_datasets(state)
    active_points = state.datasets[st.session_state.active_dataset].points
    undo_label = "Undo data point" if state.point_count else "Undo reference point"
    st.button(undo_label, on_click=undo_point, disabled=picked == 0 or bool(state.point_count and not active_points), width="stretch")
    st.button(
        "Reset calibration", on_click=reset_calibration, disabled=picked == 0,
        help="Clear all reference points and datasets for this image.", width="stretch",
    )


def plot_fraction(value: float, low: float, high: float) -> float:
    if low == high:
        return 0.5
    span = high - low
    if isfinite(span):
        return (value - low) / span
    return (value / 2 - low / 2) / (high / 2 - low / 2)


def render_reconstruction(state: DigitizerState, labels: tuple[str, str]) -> None:
    points = [(point.coordinates, dataset.color) for dataset in state.datasets.values() for point in dataset.points]
    xs, ys = zip(*(coordinates for coordinates, _ in points))
    x_low, x_high = min(xs), max(xs)
    y_low, y_high = min(ys), max(ys)
    x_ticks = (x_low,) if x_low == x_high else (x_low, x_high)
    y_ticks = (y_high,) if y_low == y_high else (y_high, y_low)
    x_labels = "".join(f"<span>{value:.8g}</span>" for value in x_ticks)
    y_labels = "".join(f"<span>{value:.8g}</span>" for value in y_ticks)
    dots = []
    x_scale = log10 if state.calibration and state.calibration.x_log else float
    y_scale = log10 if state.calibration and state.calibration.y_log else float
    for (x, y), color in points:
        left = 100 * plot_fraction(x_scale(x), x_scale(x_low), x_scale(x_high))
        bottom = 100 * plot_fraction(y_scale(y), y_scale(y_low), y_scale(y_high))
        dots.append(f'<span style="left:{left:.6f}%;bottom:{bottom:.6f}%;background:{color}" title="X {x:.8g}, Y {y:.8g}"></span>')
    st.html(f"""
        <div class="reconstruction" role="img" aria-label="Scatter plot of {len(points)} extracted points">
          <div class="reconstruction-y">{y_labels}</div>
          <div class="reconstruction-plot"><div class="reconstruction-dots">{"".join(dots)}</div></div>
          <div class="reconstruction-x">{x_labels}</div>
          <span class="reconstruction-x-title">{escape(labels[0])}</span><span class="reconstruction-y-title">{escape(labels[1])}</span>
        </div>
    """)


def render_workspace(state: DigitizerState, image: GraphImage | None, show_markers: bool, labels: tuple[str, str]) -> None:
    if image is None:
        st.html('<h2 class="panel-title">Graph workspace</h2>')
        st.html("""
            <div class="workspace-empty">
              <div class="empty-label"><strong>No graph loaded</strong><span>Upload a graph to start placing reference points.</span></div>
            </div>
        """)
        return
    title, zoom = st.columns([2, 1], vertical_alignment="center")
    title.html('<h2 class="panel-title">Graph workspace</h2>')
    with zoom:
        st.select_slider(
            "Graph zoom", options=(1, 1.5, 2, 3, 4),
            format_func=lambda level: f"{level:g}×", key="graph_zoom",
        )
    markers = []
    if show_markers:
        for number, (x, y) in enumerate(state.reference_pixels, start=1):
            markers.append({"x": x, "y": y, "label": str(number), "kind": "reference"})
        for dataset in state.datasets.values():
            for x, y in (point.pixel for point in dataset.points):
                markers.append({"x": x, "y": y, "color": dataset.color, "kind": "extracted"})
    graph_key = f"graph_{st.session_state.graph_version}"
    graph_component(
        data={
            "image": image.source, "width": image.width, "height": image.height, "markers": markers,
            "acceptingClicks": state.calibration is not None or len(state.reference_pixels) < len(REFERENCE_PROMPTS),
            "calibration": asdict(state.calibration) if state.calibration else None,
            "zoom": st.session_state.graph_zoom,
            "labels": labels,
        },
        key=graph_key,
        on_pick_change=lambda: record_click(graph_key, image.width, image.height),
    )
    if show_markers:
        items = ['<span><i class="ref"></i>Reference point</span>']
        if state.calibration:
            items.extend(f'<span><i style="background:{dataset.color}"></i>{escape(dataset.name)}</span>' for dataset in state.datasets.values())
        st.html(f'<div class="legend">{"".join(items)}</div>')
    if state.point_count:
        with st.expander("Reconstructed graph"):
            render_reconstruction(state, labels)


def render_results(state: DigitizerState, image: GraphImage | None, labels: tuple[str, str]) -> None:
    st.html('<h2 class="panel-title">Results</h2>')
    status = "Calibrated" if state.calibration else f"{len(state.reference_pixels)} of 4 picked" if image else "Awaiting image"
    status_class = "ready" if state.calibration else ""
    st.html(f"""
        <div class="summary">
          <div><span>Total points</span><strong>{state.point_count}</strong></div>
          <div><span>Calibration</span><strong class="{status_class}">{status}</strong></div>
        </div>
    """)
    dataset_id = st.session_state.active_dataset
    dataset = state.datasets[dataset_id]
    if image and dataset.points:
        st.html(f'<div class="legend"><span><i style="background:{dataset.color}"></i>{escape(dataset.name)}</span></div>')
        st.caption("Edit a cell and press Enter or Tab to move its marker.")
        editor_key = f"coordinates_{st.session_state.graph_version}_{dataset_id}"
        table_component(
            key=editor_key,
            data={"labels": labels, "rows": [[repr(value) for value in point.coordinates] for point in dataset.points]},
            on_edit_change=lambda: edit_point(editor_key, dataset_id, image),
        )
    else:
        message = "Click the graph to add a point to this dataset." if state.calibration else "Extracted coordinates will appear here."
        st.html(f'<div class="results-empty">{message}</div>')
    if state.edit_error:
        st.error(state.edit_error)

    st.html("""
        <section class="instruction" aria-labelledby="export-title">
          <h3 id="export-title">Export your data.</h3>
          <p>Download your extracted X and Y coordinates as a CSV (Comma-Separated Values) file.
          This format allows you to open, edit and analyze your data in Microsoft Excel, Google Sheets or Python.</p>
        </section>
    """)
    if state.point_count:
        st.download_button(
            "Download CSV", csv_data(state.datasets, *labels), file_name="digitized-points.csv",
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
            "Graph image · PNG, JPG, GIF, TIFF, BMP", type=IMAGE_EXTENSIONS, on_change=reset_calibration,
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
        labels = ("X", "Y")
        if image is None:
            st.caption("Upload a graph with readable axis ticks.")
            show_markers = False
        else:
            dimensions = f"{image.width:,} × {image.height:,} px"
            st.caption(f"{dimensions} · {image.note}" if image.note else dimensions)
            labels = render_axis_settings(state)
            render_calibration(state, st.session_state.graph_version, image)
            show_markers = st.toggle("Show graph markers", value=True, key="show_markers")
        with st.expander("Quick help"):
            st.markdown(
                "1. Upload a graph with readable ticks. Set the labels and scales under **Axis labels and scales**.\n"
                "2. Pick two widely spaced ticks on each axis, X first. Enter the numbers next to your clicks.\n"
                "3. Zoom in and scroll the graph for precise clicks. Select a dataset, then click to add points. Edit a cell and press Enter or Tab to move its marker.\n"
                "4. Download all datasets in one side-by-side CSV. Use **Undo** to remove the last point in the active dataset."
            )
    with header:
        render_header(state, image is not None)
    with workspace, st.container(key="workspace"):
        render_workspace(state, image, show_markers, labels)
    with results, st.container(key="results"):
        render_results(state, image, labels)
    st.html('<footer class="course-footer">University of Waterloo <span>· NE111</span></footer>')
