"""Catalog and file access for the bundled sample networks.

Samples come in two groups (ADR 0070): the networks of the thesis evaluation,
listed first, and the rest. A sample may ship its initial layout as a display
snapshot (ADR 0028), which loading restores instead of computing a layout.
"""

import gzip
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

SAMPLE_DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "samples"


@dataclass(frozen=True)
class SampleNetwork:
    id: str
    name: str
    description: str
    asset_filename: str
    node_count: int
    edge_count: int
    source_url: str
    group: Literal["experiment", "more"] = "more"
    # A `view-snapshot` JSON written by scripts/precompute_sample_layouts.sh.
    layout_filename: str | None = None

    @property
    def upload_filename(self) -> str:
        return f"{self.name}.graphml"

    def public_data(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("asset_filename")
        data.pop("layout_filename")
        return data


SYLLABUS_SOURCE_URL = "https://syllabus.chs.nihon-u.ac.jp/op/bunri.html"


def _experiment_set(letter: str, scope: str, base: str, nodes: int, edges: int):
    return SampleNetwork(
        id=f"syllabus-set-{letter.lower()}",
        name=f"Set {letter}: {scope}",
        description=(f"{base} and the courses linked to it by syllabus similarity."),
        asset_filename=f"syllabus-set-{letter.lower()}.graphml.gz",
        node_count=nodes,
        edge_count=edges,
        source_url=SYLLABUS_SOURCE_URL,
        group="experiment",
        layout_filename=f"syllabus-set-{letter.lower()}.layout.json",
    )


def _syllabus_network(
    program: str, name: str, description: str, nodes: int, edges: int
):
    return SampleNetwork(
        id=f"syllabus-{program}",
        name=name,
        description=description,
        asset_filename=f"syllabus-{program}.graphml.gz",
        node_count=nodes,
        edge_count=edges,
        source_url=SYLLABUS_SOURCE_URL,
    )


SAMPLE_NETWORKS = (
    _experiment_set(
        "X", "Information Science courses", "博物館実習１（学内）／勝木言一郎", 23, 195
    ),
    _experiment_set("Y", "Department courses", "社会福祉調査法", 22, 121),
    _experiment_set("Z", "Graduate courses", "気圏科学特論I", 21, 143),
    SampleNetwork(
        id="karate-club",
        name="Zachary's Karate Club",
        description="A weighted friendship network from a university karate club.",
        asset_filename="karate-club.graphml",
        node_count=34,
        edge_count=78,
        source_url=(
            "https://networkx.org/documentation/stable/reference/generated/"
            "networkx.generators.social.karate_club_graph.html"
        ),
    ),
    SampleNetwork(
        id="les-miserables",
        name="Les Misérables",
        description="Character co-appearances in Victor Hugo's novel.",
        asset_filename="les-miserables.graphml",
        node_count=77,
        edge_count=254,
        source_url=(
            "https://networkx.org/documentation/stable/reference/generated/"
            "networkx.generators.social.les_miserables_graph.html"
        ),
    ),
    SampleNetwork(
        id="florentine-families",
        name="Florentine Families",
        description="Marriage ties among prominent Renaissance Florentine families.",
        asset_filename="florentine-families.graphml",
        node_count=15,
        edge_count=20,
        source_url=(
            "https://networkx.org/documentation/stable/reference/generated/"
            "networkx.generators.social.florentine_families_graph.html"
        ),
    ),
    SampleNetwork(
        id="davis-southern-women",
        name="Davis Southern Women",
        description="A bipartite network linking women to social events they attended.",
        asset_filename="davis-southern-women.graphml",
        node_count=32,
        edge_count=89,
        source_url=(
            "https://networkx.org/documentation/stable/reference/generated/"
            "networkx.generators.social.davis_southern_women_graph.html"
        ),
    ),
)

SAMPLE_NETWORKS += (
    _syllabus_network(
        "info-sci",
        "Syllabi: Information Science",
        "Courses Information Science students can take, linked by syllabus similarity.",
        457,
        6914,
    ),
    _syllabus_network(
        "info-sci-full",
        "Syllabi: Information Science (full text)",
        "The Information Science network with each syllabus's text as attributes.",
        457,
        6914,
    ),
    _syllabus_network(
        "bachelor-major",
        "Syllabi: Department courses",
        "Department courses of all 18 undergraduate departments, "
        "linked by syllabus similarity.",
        2124,
        60953,
    ),
    _syllabus_network(
        "bachelor-major-full",
        "Syllabi: Department courses (full text)",
        "The department course network with each syllabus's text as attributes.",
        2124,
        60953,
    ),
    _syllabus_network(
        "master-division",
        "Syllabi: Graduate courses",
        "Master's courses of every major, grouped by major or division, "
        "linked by syllabus similarity.",
        690,
        10208,
    ),
    _syllabus_network(
        "master-division-full",
        "Syllabi: Graduate courses (full text)",
        "The graduate course network with each syllabus's text as attributes.",
        690,
        10208,
    ),
)

_SAMPLES_BY_ID = {sample.id: sample for sample in SAMPLE_NETWORKS}


def list_samples() -> list[dict[str, Any]]:
    """Return the public catalog in its curated display order."""
    return [sample.public_data() for sample in SAMPLE_NETWORKS]


def get_sample(sample_id: str) -> SampleNetwork | None:
    """Resolve a public sample ID through the fixed allowlist."""
    return _SAMPLES_BY_ID.get(sample_id)


def load_graphml(sample: SampleNetwork) -> str:
    """Read one allowlisted bundled GraphML asset as UTF-8 text.

    Large samples are stored gzip-compressed (`.graphml.gz`).
    """
    path = SAMPLE_DATA_DIR / sample.asset_filename
    if path.suffix == ".gz":
        return gzip.decompress(path.read_bytes()).decode("utf-8")
    return path.read_text(encoding="utf-8")


def load_saved_layout(sample: SampleNetwork) -> dict[str, Any] | None:
    """The sample's bundled display snapshot, or None when it has none."""
    if sample.layout_filename is None:
        return None
    return json.loads(
        (SAMPLE_DATA_DIR / sample.layout_filename).read_text(encoding="utf-8")
    )
