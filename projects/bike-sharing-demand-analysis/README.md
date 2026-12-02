# Bike Sharing Demand Analysis

This project examines how season, weather conditions, and feeling temperature relate to daily bike-sharing demand in Washington, D.C.

## Research question

How do season, weather conditions, and temperature relate to daily bike-sharing demand?

## Dataset and permissions

The analysis uses the daily records from the [UCI Bike Sharing Dataset](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset). The data describes Capital Bikeshare in Washington, D.C. from 2011 through 2012.

**Citation:** Fanaee-T, H. (2013). *Bike Sharing Dataset*. UCI Machine Learning Repository. https://doi.org/10.24432/C5W894

The UCI dataset page identifies the dataset as available under the [Creative Commons Attribution 4.0 International (CC BY 4.0) license](https://creativecommons.org/licenses/by/4.0/). Retain the citation and attribution when reusing it.

The repository includes the daily source file at `data/day.csv` for immediate reproducibility. If it is absent, the notebook downloads the UCI archive and extracts only the daily CSV. See [data/README.md](data/README.md) for the source and download details.

## Methods and tools

- Python, pandas, NumPy, Matplotlib, and seaborn
- Validate required fields, dates, category codes, and non-negative rental counts
- Summarize daily rentals by calendar month and weather category
- Calculate Pearson correlation between normalized feeling temperature (`atemp`) and rentals
- Run automated tests on small fixture data, independently of the live download

## Findings

The notebook computes these findings directly from `data/day.csv` when run from top to bottom:

- The highest monthly average was **7,286 rentals per day in September 2012**; the lowest was **1,232 rentals per day in January 2011**.
- Normalized feeling temperature and daily rentals had a **Pearson correlation of 0.63**, a positive association in this dataset.
- Clear or partly cloudy days had the highest average rentals (**4,877 per day**); light rain or snow had the lowest (**1,803 per day**).

These are descriptive results for this dataset. They do not show that temperature or weather caused demand to change.

## Visualizations

### Monthly average daily rentals

![Average daily bike rentals by month](figures/monthly_rentals.png)

### Feeling temperature and daily rentals

![Feeling temperature and daily bike rentals](figures/temperature_vs_rentals.png)

### Average rentals by weather

![Average daily bike rentals by weather condition](figures/weather_rentals.png)

## Project files

```text
.
├── data/
│   ├── day.csv
│   └── README.md
├── figures/
│   ├── monthly_rentals.png
│   ├── temperature_vs_rentals.png
│   └── weather_rentals.png
├── notebooks/
│   └── bike_sharing_analysis.ipynb
├── src/
│   └── analysis.py
├── tests/
│   ├── fixtures/
│   │   └── sample_day.csv
│   └── test_analysis.py
├── .gitignore
├── README.md
└── requirements.txt
```

## Reproduce the analysis

Python 3.11 is used for the pinned dependencies. Run these commands from the repository root to enter this project directory, create an environment, install packages, and run the tests:

```powershell
Set-Location projects/bike-sharing-demand-analysis
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m ipykernel install --sys-prefix --name bike-sharing-py311 --display-name "Python 3.11 (Bike Sharing)"
python -m pytest tests/ -q
```

To run the analysis, start Jupyter from this project directory, open the notebook, and choose **Run All**:

```powershell
python -m jupyter notebook notebooks/bike_sharing_analysis.ipynb
```

The notebook uses the included `data/day.csv`. If that file is missing, it downloads the UCI archive. In Jupyter, select the **Python 3.11 (Bike Sharing)** kernel registered above, then choose **Run All**. The notebook saves the three figures into this project's `figures/` directory. The tests use a small local fixture and do not contact UCI.

## Limitation

This is an observational analysis of one bike-sharing system over two years. Temperature, season, weather, calendar effects, and other factors can change together. The reported associations do not establish causation and may not generalize to other cities or time periods.

## Privacy and responsible sharing

The analysis uses a public, attributed dataset and does not require API keys. Before publishing, review the repository contents and Git history for credentials, personal data, or restricted material.
