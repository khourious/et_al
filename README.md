[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](https://github.com/the-shop/mitnc/blob/main/LICENSE)

# et_al: bibliometric indicators for a researcher's publications

This repository contains a Python command-line script that retrieves a researcher's publications from OpenAlex and cross-references their journals with the SCImago Journal Rank.

## INSTALLATION

### Linux

```sh
git clone --recursive https://github.com/khourious/et_al.git
cd et_al
chmod -R +x INSTALL_Unix
bash -i INSTALL_Unix
```

After installation, refresh your shell configuration:
```sh
source ~/.bashrc
```

### macOS

```sh
git clone --recursive https://github.com/khourious/et_al.git
cd et_al
chmod -R +x INSTALL_MacOS
bash -i INSTALL_MacOS
```

After installation, refresh your shell configuration:
```sh
source ~/.zshrc
```

## INPUT DATA FORMATS

To run **et_al**, you need to provide a SCImago CSV, an OpenAlex author ID, and an OpenAlex API key.

### SCImago

1. Go to the [SCImago Journal & Country Rank](https://www.scimagojr.com/journalrank.php) page, choose the most recent year, and click **Download** to download the journal ranking as a CSV file.

The following columns are required:
- **Title**: journal title
- **Issn**: journal ISSN(s)
- **SJR**: SCImago Journal Rank indicator
- **SJR Best Quartile**: journal quartile (`Q1`, `Q2`, `Q3`, or `Q4`)

Journals are matched first by ISSNs returned by OpenAlex (including ISSN-L), then by normalized journal title, and finally by a fuzzy title match with a cutoff of 0.93. If no journal is found, the script prints a warning and uses `NA`.

### OpenAlex

1. Sign in (or create a free account), then go to [OpenAlex API key](https://openalex.org/settings/api-key) to get an API key.
2. Search for your author name on [OpenAlex](https://openalex.org) and open your author profile to find the author identifier. Multiple IDs may be supplied as a comma-separated list.

The script retrieves works associated with the supplied author ID(s) and uses OpenAlex cursor pagination to fetch all results. The query is limited to the types `article`, `editorial`, `letter`, and `review`; preprints, datasets, books, book chapters, and conference proceedings are not included. Citation counts and FWCI are a snapshot of OpenAlex at execution time and change over time. Re-running the script later may return different values for the same publication.

## USAGE

Activate the `et_al` environment:

```sh
micromamba activate et_al
```

Then run the script from the repository root, providing the SCImago CSV path, the OpenAlex author ID(s), and your OpenAlex API key:

```
usage: et_al.py [-h] -sjr CSV -authorId OPENALEXID -apiKey APIKEY [-startYear YEAR]

et al. bibliometric indicators for a researcher's publications

options:
  -h, --help            show this help message and exit
  -sjr CSV              path to the SCImago CSV file
  -authorId OPENALEXID  OpenAlex author ID(s), comma-separated (required)
  -apiKey APIKEY        OpenAlex API key (required)
  -startYear YEAR       exclude publications before YEAR (optional)
  ```

If the author has more than one OpenAlex ID, separate the IDs with commas: `A5023888391,A1234567890`

Use `-startYear YEAR` to exclude publications before a specified year. Without `-startYear`, the script prints a warning when it detects an isolated early publication year separated from the remaining publications by a gap of at least 5 years. This may indicate an OpenAlex author-disambiguation error.

## OUTPUT FILES

### SJR QUARTILE

`pubmetrics-sjr.pdf` is a stacked bar chart by year. The x-axis shows the year, the y-axis shows the number of publications, and each segment represents a SCImago quartile: **Q1** corresponds to 75–99 percentile, **Q2** to 50–74, **Q3** to 25–49, and **Q4** to 0–24; NA covers journals with no available quartile or not found in the CSV.

### PUBLICATIONS AND CITATIONS BY YEAR

`pubmetrics-cityr.pdf` is a bar-and-line chart by year. The x-axis shows the year, the y1-axis (left) shows the number of publications, and the y2-axis (right) shows the citations received.

### FWCI METRIC AND AUTHORSHIP POSITION

`pubmetrics-fwci.pdf` is a grid heatmap. Each row represents a year, and each square represents a publication, in the order in which it appears in that year's dataset. The colormap represents the publication's FWCI (*Field-Weighted Citation Impact*) from OpenAlex. FWCI compares the citations of a publication with the average expected for similar works in the same field, document type, and publication year. A value of 1.00 is the expected average; above 1.00 is above average, and below 1.00 is below average. For example, an FWCI of 1.48 means 48% more citations than expected. The chart also indicates the author's position in the article (first, last and single-author).

### SUMMARY

`pubmetrics-summary.csv` is an author-level summary, which contains the OpenAlex data (publication metadata, authorship role, citations, and FWCI) and the SCImago data (SJR, SJR Best Quartile, and journal categories).

## AI ASSISTANCE

Generative IA assistance was provided by **DeepSeek Harness** (DeepSeek-V4.1-Flash) in collaboration with the project owner. The model was used to assist in generating and revising the repository's code and documentation. All generated code and text were carefully reviewed and validated by the project owner for technical correctness, conceptual fidelity, and linguistic adequacy. The project owner assumes responsibility for the final content in compliance with the Scientific Integrity Policies established by [CNPq Ordinance No. 2,664/2026](https://www.gov.br/museugoeldi/pt-br/a-instituicao/pesquisa/comite-de-etica-em-pesquisa/portaria-cnpq-no-2-664-de-6-de-marco-de-2026-portaria-cnpq-no-2-664-de-6-de.pdf) and [CAPES Ordinance No. 494/2026](https://mecnormas.mec.gov.br/pesquisa/detalhar/16577).
