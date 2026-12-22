import argparse, csv, json, os, re, sys, time, unicodedata
import urllib.error, urllib.parse, urllib.request
from collections import Counter
from datetime import date
from difflib import get_close_matches
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import cm, colors, patches, ticker


OPENALEX_WORK_FIELDS = ",".join(
    (
        "id",
        "doi",
        "display_name",
        "type",
        "publication_year",
        "publication_date",
        "primary_location",
        "locations",
        "authorships",
        "counts_by_year",
        "cited_by_count",
        "fwci",
    )
)

API_KEY = ""


def normalize_doi(value: object) -> str | None:
    match = re.search(r"10\.\d{4,9}/[^\s<>\"']+", str(value or ""), re.IGNORECASE)
    if not match:
        return None
    doi = match.group(0).rstrip(".,;:")
    while doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1]
    while doi.endswith("]") and doi.count("]") > doi.count("["):
        doi = doi[:-1]
    return doi.rstrip(".,;:").lower() or None


def normalize_issn(value: object) -> str | None:
    text = str(value or "").upper()
    match = re.search(r"(?<!\d)(\d{4})[-\s]?(\d{3}[\dX])(?!\d)", text)
    return (match.group(1) + match.group(2)) if match else None


def extract_issns(value: object) -> list[str]:
    if isinstance(value, (list, tuple)):
        result: list[str] = []
        for item in value:
            result.extend(extract_issns(item))
        return result
    text = str(value or "").upper()
    return list(
        dict.fromkeys(
            a + b
            for a, b in re.findall(r"(?<!\d)(\d{4})[-\s]?(\d{3}[\dX])(?!\d)", text)
        )
    )


def normalize_text(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&", " and ")
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def to_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip().replace(" ", "")
    if not text or text in {"-", "–", "—", "NA"}:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def read_scimago(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"SCImago CSV not found: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=";")
        fields = reader.fieldnames or []
        required = {"Title", "Issn", "SJR", "SJR Best Quartile"}
        if not required.issubset(fields):
            raise ValueError(
                "SCImago CSV is missing columns: "
                + ", ".join(sorted(required.difference(fields)))
            )

        years = [
            int(year)
            for field in fields
            for year in re.findall(r"\(((?:19|20)\d{2})\)", field)
        ]
        if years:
            year = Counter(years).most_common(1)[0][0]
        else:
            match = re.search(r"((?:19|20)\d{2})", path.name)
            year = int(match.group(1)) if match else 0

        by_issn: dict[str, dict] = {}
        by_title: dict[str, dict] = {}
        for row in reader:
            title = (row.get("Title") or "").strip()
            if not title:
                continue
            quartile = re.search(
                r"\bQ[1-4]\b", (row.get("SJR Best Quartile") or "").upper()
            )
            record = {
                "quartile": quartile.group(0) if quartile else "NA",
                "sjr": to_float(row.get("SJR")),
                "categories": (row.get("Categories") or "").strip(),
            }
            for issn in extract_issns(row.get("Issn")):
                by_issn.setdefault(issn, record)
            by_title.setdefault(normalize_text(title), record)

    if not by_title:
        raise ValueError(f"SCImago CSV contains no journal rows: {path}")
    return by_issn, by_title, year


def get_json(url: str):
    if API_KEY:
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
        query.setdefault("api_key", API_KEY)
        url = urllib.parse.urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                parts.path,
                urllib.parse.urlencode(query),
                parts.fragment,
            )
        )
    for attempt in range(3):
        try:
            request = urllib.request.Request(
                url, headers={"Accept": "application/json", "User-Agent": "pubmetrics/1.0"}
            )
            with urllib.request.urlopen(request, timeout=45) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise


def validate_author_ids(author_ids: str) -> tuple[list[str], str]:
    raw_items = [item.strip() for item in (author_ids or "").split(",") if item.strip()]
    if not raw_items:
        raise ValueError("No OpenAlex author ID provided")
    normalized_ids: list[str] = []
    first_display = ""
    for raw in raw_items:
        if raw.startswith("https://openalex.org/"):
            raw = raw.rsplit("/", 1)[-1]
        if not raw.startswith("A"):
            raise ValueError(
                f"Invalid OpenAlex author ID (expected A...): {raw}"
            )
        normalized = f"https://openalex.org/{raw}"
        url = f"https://api.openalex.org/authors/{raw}"
        try:
            data = get_json(url)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise ValueError(f"OpenAlex author ID not found: {normalized}") from error
            raise
        if not data or data.get("id") != normalized:
            raise ValueError(f"OpenAlex author ID not found: {normalized}")
        display = data.get("display_name") or ""
        print(f"  OpenAlex author check OK: {normalized} ({display})")
        normalized_ids.append(normalized)
        if not first_display:
            first_display = display
    return normalized_ids, first_display


def fetch_author_works(author_ids: list[str]) -> list[dict]:
    author_keys = [author_id.rsplit("/", 1)[-1] for author_id in author_ids]
    works: list[dict] = []
    seen: set[str] = set()
    page_size = 100
    use_cursor = bool(API_KEY)
    cursor = "*"
    page = 1
    expected: int | None = None
    while use_cursor or page <= 100:
        params = {
            "filter": f"authorships.author.id:{'|'.join(author_keys)},type:article|editorial|letter|review",
            "per_page": str(page_size),
            "select": OPENALEX_WORK_FIELDS,
        }
        if use_cursor:
            params["cursor"] = cursor
        else:
            params["page"] = str(page)
        query = urllib.parse.urlencode(params)
        document = get_json(f"https://api.openalex.org/works?{query}")
        results = document.get("results") or []
        meta = document.get("meta") or {}
        if expected is None and meta.get("count") is not None:
            expected = int(meta["count"])
        for work in results:
            work_id = str(work.get("id") or "")
            if work_id:
                if work_id in seen:
                    continue
                seen.add(work_id)
            works.append(work)
        if use_cursor:
            next_cursor = meta.get("next_cursor")
            if not results or not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        else:
            if not results or len(results) < page_size:
                break
            if expected is not None and page * page_size >= expected:
                break
            page += 1
    if expected is not None and len(works) != expected:
        if not use_cursor and len(works) >= 10000:
            print(
                "WARNING OpenAlex limits page paging without an API key to "
                f"10,000 works; fetched {len(works)} of {expected}. "
                "Set OPENALEX_API_KEY to use cursor paging for the full list."
            )
        else:
            print(
                f"WARNING OpenAlex reported {expected} works for {','.join(author_keys)}, "
                f"but {len(works)} unique works were returned"
            )
    print(f"  OpenAlex works fetched for {','.join(author_keys)}: {len(works)}")
    return works


def build_publications(
    selected_works: list[tuple[dict, int | None]],
    by_issn: dict[str, dict],
    by_title: dict[str, dict],
    my_name: str,
    my_author_id: str,
) -> list[dict]:
    my_name_norm = normalize_text(my_name) if my_name else ""
    pubs: list[dict] = []
    for work, heading_year in selected_works:
        doi = normalize_doi(work.get("doi")) or ""
        source = (work.get("primary_location") or {}).get("source") or {}
        if not source:
            for location in work.get("locations") or []:
                source = (location or {}).get("source") or {}
                if source:
                    break
        journal = str(source.get("display_name") or "").strip()
        issns = extract_issns(source.get("issn") or [])
        if source.get("issn_l"):
            issn_l = normalize_issn(source.get("issn_l"))
            if issn_l and issn_l not in issns:
                issns.append(issn_l)
        record = next((by_issn[i] for i in issns if i in by_issn), None)
        if record is None and journal:
            normalized = normalize_text(journal)
            record = by_title.get(normalized)
            if record is None:
                close = get_close_matches(
                    normalized, by_title.keys(), n=1, cutoff=.93
                )
                if close:
                    record = by_title[close[0]]
        if record is None:
            print(
                f"WARNING journal not found in SCImago: "
                f"{journal or doi or work.get('id')}"
            )
        year = heading_year if heading_year is not None else work.get("publication_year")
        if year is None:
            print(
                f"WARNING no publication year, skipped: "
                f"{doi or work.get('id')}"
            )
            continue
        citations_by_year: dict[int, int] = {}
        for item in work.get("counts_by_year") or []:
            if (item or {}).get("year") is not None:
                citations_by_year[int(item["year"])] = int(
                    item.get("cited_by_count") or 0
                )
        fwci = work.get("fwci")
        authorships = work.get("authorships") or []
        author_role = ""
        for index, authorship in enumerate(authorships):
            author = (authorship or {}).get("author") or {}
            if (
                author.get("id") == my_author_id
                or normalize_text(author.get("display_name")) == my_name_norm
            ):
                if index == 0 and index == len(authorships) - 1:
                    author_role = "first+last"
                elif index == 0:
                    author_role = "first"
                elif index == len(authorships) - 1:
                    author_role = "last"
                break
        pubs.append(
            {
                "year": int(year),
                "doi": doi,
                "openalex_id": work.get("id") or "",
                "title": work.get("display_name") or "",
                "type": work.get("type") or "",
                "journal": journal,
                "issn": "; ".join(
                    f"{issn[:4]}-{issn[4:]}" if len(issn) == 8 else issn
                    for issn in issns
                ),
                "publication_year": work.get("publication_year"),
                "publication_date": work.get("publication_date") or "",
                "sjr_quartile": (record or {}).get("quartile", "NA"),
                "sjr": (record or {}).get("sjr"),
                "sjr_categories": (record or {}).get("categories", ""),
                "fwci": float(fwci) if fwci is not None else None,
                "author_role": author_role,
                "cited_by_count": int(work.get("cited_by_count") or 0),
                "citations_by_year": citations_by_year,
            }
        )
    return pubs


def build_tables(pubs: list[dict]):
    qualities = ("Q1", "Q2", "Q3", "Q4", "NA")
    all_years = {pub["year"] for pub in pubs}
    for pub in pubs:
        all_years.update(pub["citations_by_year"])
    years = list(range(min(all_years), max(all_years) + 1))
    by_year = {year: [p for p in pubs if p["year"] == year] for year in years}
    sjr_rows = []
    cityr_rows = []
    for year in years:
        counts = Counter(p["sjr_quartile"] for p in by_year[year])
        sjr_rows.append({"year": year, **{q: counts.get(q, 0) for q in qualities}})
        cityr_rows.append(
            {
                "year": year,
                "publications": len(by_year[year]),
                "citations_received": sum(
                    p["citations_by_year"].get(year, 0) for p in pubs
                ),
            }
        )
    fwci_rows = [
        {
            "year": year,
            "position": position,
            "fwci": pub["fwci"],
            "author_role": pub["author_role"],
        }
        for year in years
        for position, pub in enumerate(by_year[year], 1)
    ]
    summary_rows = [
        {
            key: pub[key]
            for key in (
                "year",
                "doi",
                "journal",
                "issn",
                "publication_year",
                "publication_date",
                "sjr_quartile",
                "sjr",
                "sjr_categories",
                "fwci",
                "author_role",
                "cited_by_count",
                "openalex_id",
                "title",
                "type",
            )
        }
        for pub in sorted(pubs, key=lambda item: item["year"])
    ]
    return years, sjr_rows, cityr_rows, fwci_rows, summary_rows


def write_csv(prefix: str, rows: list[dict], out_dir: Path) -> None:
    path = out_dir / f"pubmetrics-{prefix}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def save_figure(fig, name: str, out_dir: Path) -> None:
    fig.savefig(
        out_dir / f"pubmetrics-{name}.pdf",
        bbox_inches="tight",
        facecolor="white",
    )
    plt.close(fig)


def year_axis_width(years: list[int]) -> float:
    return max(7.6, min(28, 2.6 + 0.32 * len(years)))


def set_year_ticks(ax, years: list[int]) -> None:
    step = max(1, (len(years) + 23) // 24)
    ticks = list(years[::step])
    if ticks[-1] != years[-1]:
        ticks.append(years[-1])
    ax.set_xticks(ticks)
    ax.set_xticklabels(ticks, rotation=45, ha="right")
    ax.tick_params(axis="x", labelsize=9 if len(years) <= 24 else 8)


def plot_sjr(rows: list[dict], out_dir: Path) -> None:
    qualities = ("Q1", "Q2", "Q3", "Q4", "NA")
    quality_colors = {
        "Q1": "#2E8B57",
        "Q2": "#377EB8",
        "Q3": "#F28E2B",
        "Q4": "#D62728",
        "NA": "#A6A6A6",
    }
    years = [row["year"] for row in rows]
    width = year_axis_width(years)
    fig, ax = plt.subplots(figsize=(width, 5))
    bottoms = [0 for _ in years]
    for quality in qualities:
        values = [row[quality] for row in rows]
        ax.bar(
            years,
            values,
            bottom=bottoms,
            color=quality_colors[quality],
            edgecolor="white",
            linewidth=.6,
            width=.68,
        )
        bottoms = [bottom + value for bottom, value in zip(bottoms, values)]
    ax.set_ylim(0, max(bottoms or [0]) * 1.16 or 1)
    ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
    set_year_ticks(ax, years)
    ax.set_ylabel("Publications")
    ax.set_xlabel("Year")
    ax.spines[["top", "right"]].set_visible(False)
    handles = [patches.Patch(facecolor=quality_colors[q], label=q) for q in qualities]
    ax.legend(
        handles=handles,
        labels=list(qualities),
        loc="lower center",
        bbox_to_anchor=(.5, 1.02),
        ncol=5,
        frameon=False,
        columnspacing=1.5,
    )
    fig.subplots_adjust(
        left=.85 / width, right=.98, bottom=.15, top=.84
    )
    save_figure(fig, "sjr", out_dir)


def plot_cityr(rows: list[dict], out_dir: Path) -> None:
    bar_color = "#111111"
    line_color = "#D62728"
    years = [row["year"] for row in rows]
    publications = [row["publications"] for row in rows]
    citations = [row["citations_received"] for row in rows]

    width = year_axis_width(years)
    fig, ax = plt.subplots(figsize=(width, 5))
    bars = ax.bar(years, publications, color=bar_color, width=.68, label="Publications")
    ax.set_ylabel("Publications")
    ax.set_xlabel("Year")
    ax.set_ylim(bottom=0)
    ax.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
    set_year_ticks(ax, years)
    ax.spines[["top", "right"]].set_visible(False)

    ax2 = ax.twinx()
    (line,) = ax2.plot(
        years,
        citations,
        color=line_color,
        marker="D",
        markersize=5.5,
        linewidth=2,
        label="Citations",
    )
    ax2.set_ylabel("Citations", rotation=270, labelpad=18)
    ax2.set_ylim(bottom=0)
    ax2.yaxis.set_major_locator(ticker.MaxNLocator(integer=True))
    for side in ("top", "left", "bottom"):
        ax2.spines[side].set_visible(False)
    ax2.spines["right"].set_visible(True)
    ax.legend(
        handles=[bars, line],
        labels=["Publications", "Citations"],
        loc="lower center",
        bbox_to_anchor=(.5, 1.02),
        ncol=2,
        frameon=False,
        columnspacing=2,
    )
    fig.subplots_adjust(
        left=.85 / width, right=1 - .85 / width, bottom=.15, top=.84
    )
    save_figure(fig, "cityr", out_dir)


def plot_fwci(rows: list[dict], years: list[int], out_dir: Path) -> None:
    by_year = {year: [row for row in rows if row["year"] == year] for year in years}
    max_count = max((len(items) for items in by_year.values()), default=1)
    norm = colors.Normalize(vmin=0, vmax=10, clip=True)
    cmap = colors.LinearSegmentedColormap.from_list(
        "fwci_light_green_dark_green",
        ["#D9F0D3", "#A6DBA0", "#5AAE61", "#1B7837", "#00441B"],
    )

    cell_size = .43
    figure_width = max(6.6, 1.5 + max_count * cell_size)
    figure_height = max(4.8, 2.2 + len(years) * cell_size)
    fig, ax = plt.subplots(figsize=(figure_width, figure_height))
    for row, year in enumerate(years):
        for col, item in enumerate(by_year[year]):
            fwci = item["fwci"]
            role = item.get("author_role", "")
            color = cmap(norm(fwci)) if fwci is not None else "#D9D9D9"
            edge_color, linewidth = "#777777", .45
            if role == "first":
                edge_color, linewidth = "#D62728", 1.1
            elif role == "last":
                edge_color, linewidth = "#1F5FBF", 1.1
            elif role == "first+last":
                edge_color, linewidth = "#000000", 1.3
            ax.add_patch(
                patches.Rectangle(
                    (col, row),
                    .94,
                    .94,
                    facecolor=color,
                    edgecolor=edge_color,
                    linewidth=linewidth,
                )
            )
            if fwci is None:
                label, text_color = "NA", "#333333"
            else:
                label = f"{fwci:.3f}"
                luminance = (
                    .2126 * color[0] + .7152 * color[1] + .0722 * color[2]
                )
                text_color = "white" if luminance < .55 else "black"
            ax.text(
                col + .47,
                row + .47,
                label,
                ha="center",
                va="center",
                fontsize=7.5,
                color=text_color,
            )

    ax.set_xlim(0, max_count)
    ax.set_ylim(len(years), 0)
    ax.set_yticks([i + .47 for i in range(len(years))])
    ax.set_yticklabels(years)
    ax.set_xticks([])
    ax.tick_params(axis="y", length=0, pad=5)
    ax.set_aspect("equal")
    for spine in ax.spines.values():
        spine.set_visible(False)
    fig.subplots_adjust(
        left=.65 / figure_width,
        right=1 - .20 / figure_width,
        top=1 - .18 / figure_height,
        bottom=1 / figure_height,
    )
    fig.canvas.draw()
    plot_position = ax.get_position()
    colorbar_width_in = min(4, plot_position.width * figure_width * .35)
    colorbar_height_in = .14
    colorbar_ax = fig.add_axes(
        [
            plot_position.x0,
            .32 / figure_height,
            colorbar_width_in / figure_width,
            colorbar_height_in / figure_height,
        ]
    )
    colorbar = fig.colorbar(
        cm.ScalarMappable(norm=norm, cmap=cmap),
        cax=colorbar_ax,
        orientation="horizontal",
    )
    colorbar.set_ticks([0, 2, 4, 6, 8, 10])
    colorbar.set_ticklabels(["0", "2", "4", "6", "8", "10"])
    colorbar.ax.tick_params(
        axis="x",
        which="both",
        top=True,
        bottom=True,
        direction="in",
        length=4,
        width=.8,
        color="white",
        labelcolor="black",
        labelsize=7,
        pad=2,
    )
    colorbar.ax.set_title("FWCI", fontsize=8, loc="left", pad=4)
    colorbar.outline.set_visible(True)
    colorbar.outline.set_edgecolor("#777777")
    colorbar.outline.set_linewidth(.45)
    save_figure(fig, "fwci", out_dir)


def warn_about_year_gap(pubs: list[dict]) -> None:
    counts = Counter(pub["year"] for pub in pubs)
    years = sorted(counts)
    for index in range(1, len(years)):
        gap = years[index] - years[index - 1]
        if gap < 5:
            continue
        early_count = sum(counts[year] for year in years[:index])
        if early_count <= max(2, len(pubs) // 100):
            print(
                f"WARNING {early_count} publication(s) from "
                f"{years[0]}-{years[index - 1]} are separated from the next "
                f"publication year ({years[index]}) by {gap} years. This may "
                "be an OpenAlex author-disambiguation error. "
                f"Use -startYear {years[index]} to exclude them."
            )
            break


def main() -> int:
    global API_KEY
    parser = argparse.ArgumentParser(
        description="\033[1;31met al.\033[0m bibliometric indicators for a researcher's publications",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument('-sjr', required=True, type=Path, metavar='CSV',
                        help='path to the SCImago CSV file')
    parser.add_argument('-authorId', required=True, type=str, metavar='OPENALEXID',
                        help='OpenAlex author ID(s), comma-separated (required)')
    parser.add_argument('-apiKey', required=True, type=str, metavar='APIKEY',
                        help='OpenAlex API key (required)')
    parser.add_argument('-startYear', required=False, type=int, metavar='YEAR',
                        help='exclude publications before YEAR (optional)')
    args = parser.parse_args()
    API_KEY = args.apiKey.strip()
    out_dir = Path(f"outdir")

    print('Input Info:')
    print(f'  AUTHOR ID(S): {args.authorId}')
    print(f'  SCIMAGO CSV: {args.sjr}')

    try:
        author_ids, author_name = validate_author_ids(args.authorId)
        by_issn, by_title, sjr_year = read_scimago(args.sjr)
        works = fetch_author_works(author_ids)
        selected_works = [
            (work, None)
            for work in sorted(
                works,
                key=lambda work: (
                    work.get("publication_year") is None,
                    work.get("publication_year") or 0,
                    normalize_text(work.get("display_name")),
                    str(work.get("id") or ""),
                ),
            )
        ]
        pubs = build_publications(
            selected_works, by_issn, by_title,
            my_name=author_name,
            my_author_id=author_ids[0],
        )
        if args.startYear is None:
            warn_about_year_gap(pubs)
        else:
            kept = [pub for pub in pubs if pub["year"] >= args.startYear]
            removed = len(pubs) - len(kept)
            if removed:
                print(
                    f"  Excluded {removed} publication(s) before "
                    f"{args.startYear}"
                )
            pubs = kept
        if not pubs:
            raise ValueError("No publications could be matched to OpenAlex records.")

        years, sjr_rows, cityr_rows, fwci_rows, summary_rows = build_tables(pubs)
        out_dir.mkdir(parents=True, exist_ok=True)

        write_csv("sjr", sjr_rows, out_dir)
        write_csv("cityr", cityr_rows, out_dir)
        write_csv("fwci", fwci_rows, out_dir)
        write_csv("summary", summary_rows, out_dir)
        plot_sjr(sjr_rows, out_dir)
        plot_cityr(cityr_rows, out_dir)
        plot_fwci(fwci_rows, years, out_dir)

        print(f"Wrote {len(pubs)} publications for {min(years)}-{max(years)} to {out_dir}")
        print(f"SCImago reference year: {sjr_year}")
    except (OSError, ValueError, urllib.error.URLError, KeyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
