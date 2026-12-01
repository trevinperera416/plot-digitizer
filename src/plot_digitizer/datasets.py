import csv
from dataclasses import dataclass, field
from io import StringIO

from .calibration import Calibration, Pixel


COLORS = ("#1de0b5", "#ff9bb9", "#7dbbff", "#d5a2ff", "#ffc775", "#c2ea7a", "#ff9a79", "#90eadf")


@dataclass
class Point:
    pixel: Pixel
    coordinates: Pixel


@dataclass
class Dataset:
    name: str
    color: str
    points: list[Point] = field(default_factory=list)


@dataclass
class DigitizerState:
    reference_pixels: list[Pixel] = field(default_factory=list)
    calibration: Calibration | None = None
    datasets: dict[int, Dataset] = field(default_factory=lambda: {1: Dataset("Dataset 1", COLORS[0])})
    next_id: int = 2
    exported: bool = False
    edit_error: str = ""
    dataset_error: str = ""

    def add_dataset(self, name: str) -> int:
        used = {dataset.color for dataset in self.datasets.values()}
        color = next((color for color in COLORS if color not in used), None)
        if color is None:
            color = f"hsl({self.next_id * 137.508 % 360:.3f}, 80%, 71%)"
        dataset_id = self.next_id
        self.datasets[dataset_id] = Dataset(name, color)
        self.next_id += 1
        self.exported = False
        return dataset_id

    @property
    def point_count(self) -> int:
        return sum(len(dataset.points) for dataset in self.datasets.values())


def csv_data(datasets: dict[int, Dataset], x_label: str, y_label: str) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output)
    columns = list(datasets.values())
    writer.writerow([cell for dataset in columns for cell in (dataset.name, "")])
    writer.writerow([cell for _ in columns for cell in (x_label, y_label)])
    for index in range(max((len(dataset.points) for dataset in columns), default=0)):
        writer.writerow([
            cell
            for dataset in columns
            for cell in (dataset.points[index].coordinates if index < len(dataset.points) else ("", ""))
        ])
    return output.getvalue()
