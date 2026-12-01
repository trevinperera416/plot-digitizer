from dataclasses import dataclass
from math import hypot, isfinite, log10


type Pixel = tuple[float, float]


@dataclass(frozen=True)
class Calibration:
    x_reference: Pixel
    y_reference: Pixel
    x_direction: Pixel
    y_direction: Pixel
    determinant: float
    x_start: float
    y_start: float
    x_span: float
    y_span: float
    x_log: bool = False
    y_log: bool = False

    @classmethod
    def from_points(
        cls,
        pixels: list[Pixel],
        values: tuple[float, float, float, float],
        *,
        x_log: bool = False,
        y_log: bool = False,
    ) -> Calibration:
        x_first, x_second, y_first, y_second = pixels
        x_start, x_end, y_start, y_end = values
        if not all(isfinite(value) for value in values):
            raise ValueError("Enter finite values for both axes.")
        x_start, x_end = (axis_value(value, x_log, "X") for value in (x_start, x_end))
        y_start, y_end = (axis_value(value, y_log, "Y") for value in (y_start, y_end))
        x_span = x_end - x_start
        y_span = y_end - y_start
        if not all(isfinite(value) for value in (*values, x_span, y_span)):
            raise ValueError("Enter finite values with a finite range for each axis.")
        if x_span == 0:
            raise ValueError("Enter two different X values that match your selected ticks.")
        if y_span == 0:
            raise ValueError("Enter two different Y values that match your selected ticks.")

        x_dx, x_dy = x_second[0] - x_first[0], x_second[1] - x_first[1]
        y_dx, y_dy = y_second[0] - y_first[0], y_second[1] - y_first[1]
        if (x_dx, x_dy) == (0, 0):
            raise ValueError("The X clicks overlap. Reset calibration and pick two separate X-axis ticks.")
        if (y_dx, y_dy) == (0, 0):
            raise ValueError("The Y clicks overlap. Use Undo and pick a different Y-axis tick.")

        determinant = x_dx * y_dy - x_dy * y_dx
        if abs(determinant) <= 1e-6 * hypot(x_dx, x_dy) * hypot(y_dx, y_dy):
            raise ValueError("The two pairs of clicks follow nearly the same line. Reset calibration and pick two ticks on each axis.")

        return cls(
            x_first, y_first, (x_dx, x_dy), (y_dx, y_dy),
            determinant, x_start, y_start, x_span, y_span, x_log, y_log,
        )

    def convert(self, pixel: Pixel) -> tuple[float, float]:
        px, py = pixel
        x_dx, x_dy = self.x_direction
        y_dx, y_dy = self.y_direction
        # Resolve each displacement along its own axis, even if the image is tilted.
        x_fraction = ((px - self.x_reference[0]) * y_dy - (py - self.x_reference[1]) * y_dx) / self.determinant
        y_fraction = (x_dx * (py - self.y_reference[1]) - x_dy * (px - self.y_reference[0])) / self.determinant
        x = self.x_start + x_fraction * self.x_span
        y = self.y_start + y_fraction * self.y_span
        return (10 ** x if self.x_log else x), (10 ** y if self.y_log else y)

    def to_pixel(self, coordinates: Pixel) -> Pixel:
        x, y = coordinates
        x_fraction = (axis_value(x, self.x_log, "X") - self.x_start) / self.x_span
        y_fraction = (axis_value(y, self.y_log, "Y") - self.y_start) / self.y_span
        x_dx, x_dy = self.x_direction
        y_dx, y_dy = self.y_direction
        x_px, x_py = self.x_reference
        y_px, y_py = self.y_reference
        y_at_x_reference = (x_dx * (x_py - y_py) - x_dy * (x_px - y_px)) / self.determinant
        y_offset = y_fraction - y_at_x_reference
        return x_px + x_fraction * x_dx + y_offset * y_dx, x_py + x_fraction * x_dy + y_offset * y_dy


def axis_value(value: float, logarithmic: bool, axis: str) -> float:
    if not isfinite(value):
        raise ValueError(f"Enter a finite value for the {axis}-axis.")
    if logarithmic and value <= 0:
        raise ValueError(f"The logarithmic {axis}-axis requires values greater than zero.")
    return log10(value) if logarithmic else value
