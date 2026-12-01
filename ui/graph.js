export default function ({ parentElement, data, setTriggerValue }) {
    const surface = parentElement.querySelector(".plot-surface");
    const image = surface.querySelector("img");
    const overlay = surface.querySelector(".plot-markers");
    const viewport = parentElement.querySelector(".plot-viewport");
    const readout = parentElement.querySelector(".plot-readout");
    const xReadout = readout.querySelector(".cursor-x");
    const yReadout = readout.querySelector(".cursor-y");
    const calibration = data.calibration;
    readout.hidden = !calibration;
    readout.querySelector(".cursor-x-label").textContent = data.labels[0];
    readout.querySelector(".cursor-y-label").textContent = data.labels[1];
    viewport.style.setProperty("--plot-zoom", data.zoom);
    viewport.classList.toggle("zoomed", data.zoom > 1);
    viewport.tabIndex = data.zoom > 1 ? 0 : -1;
    viewport.setAttribute("aria-label", "Graph image viewport");
    if (image.getAttribute("src") !== data.image) image.src = data.image;
    image.width = data.width;
    image.height = data.height;
    surface.style.setProperty("--plot-ratio", data.width / data.height);
    surface.style.setProperty("--plot-width", `${Math.max(data.width, 640)}px`);
    surface.classList.toggle("can-pick", data.acceptingClicks);
    overlay.replaceChildren();

    for (const { x, y, label, kind, color } of data.markers) {
        const marker = document.createElement("span");
        marker.className = `plot-marker ${kind}`;
        marker.style.left = `${100 * x / data.width}%`;
        marker.style.top = `${100 * y / data.height}%`;
        if (color) marker.style.backgroundColor = color;
        marker.textContent = kind === "reference" ? label : "";
        overlay.append(marker);
    }

    function pixelAt(event) {
        if (!image.complete || !image.naturalWidth) return null;
        const bounds = image.getBoundingClientRect();
        return {
            x: (event.clientX - bounds.left) / bounds.width * data.width,
            y: (event.clientY - bounds.top) / bounds.height * data.height,
        };
    }

    image.onclick = (event) => {
        if (!data.acceptingClicks) return;
        const pixel = pixelAt(event);
        if (pixel) setTriggerValue("pick", pixel);
    };

    image.onpointermove = calibration ? (event) => {
        const pixel = pixelAt(event);
        if (!pixel || event.pointerType === "touch") return;
        const { x, y } = pixel;
        const { x_reference, y_reference, x_direction, y_direction, determinant } = calibration;
        const [xDx, xDy] = x_direction;
        const [yDx, yDy] = y_direction;
        // Match Calibration.convert without making pointer movement rerun Streamlit.
        const xFraction = ((x - x_reference[0]) * yDy - (y - x_reference[1]) * yDx) / determinant;
        const yFraction = (xDx * (y - y_reference[1]) - xDy * (x - y_reference[0])) / determinant;
        const graphX = calibration.x_start + xFraction * calibration.x_span;
        const graphY = calibration.y_start + yFraction * calibration.y_span;
        xReadout.textContent = formatCoordinate(calibration.x_log ? 10 ** graphX : graphX);
        yReadout.textContent = formatCoordinate(calibration.y_log ? 10 ** graphY : graphY);
    } : null;

    image.onpointerleave = () => {
        xReadout.textContent = "—";
        yReadout.textContent = "—";
    };
}

function formatCoordinate(value) {
    return value !== 0 && Math.abs(value) < .0005 ? value.toExponential(3) : value.toFixed(3);
}
