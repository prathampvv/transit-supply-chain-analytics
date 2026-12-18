# Transit | Delivery risk and order prioritisation

**Developed by [Pratham Verma](https://github.com/prathampvv)**

**Which shipments should an operations team investigate if it can review only one order in ten?**

I used 95,195 cleaned Brazilian e-commerce orders to compare two goals that can lead to different decisions. A team trying to find the most late deliveries should prioritise risk. A team trying to protect order value also needs to consider the cost of each review.

![Simulated net benefit for three review policies in August 2018](docs/review.png)

**[Open the interactive dashboard](https://prathampvv.github.io/transit-supply-chain-analytics/Transit.html)**. The self-contained snapshot includes an executive overview, route analysis, model comparison, intervention simulator and action plan. It runs without Power BI or a database. The action plan in this snapshot uses the offline template.

## What the operations team could do

In August 2018, 282 of 6,709 eligible shipments arrived late. The highest-risk 10% contained **84 late orders**. Their late rate was 12.52%, compared with 4.20% overall.

| Review policy | Reviews | Late orders identified | Merchandise value of late orders | Simulated net benefit |
|---|---:|---:|---:|---:|
| Highest probability of delay | 671 | 84 | R$17,412.70 | R$51.02 |
| Highest expected benefit, filling capacity | 671 | 78 | R$29,658.84 | R$1,030.71 |
| Only positive expected benefit | 410 | 57 | R$26,209.79 | R$1,276.78 |

**Pilot the third policy if the goal is financial return.** It used 261 fewer reviews than the risk queue, but identified 27 fewer late shipments. A service team prioritising coverage may prefer the first policy.

The queue ranks orders using calibrated delay probability × order value × 20% assumed loss × 40% assumed intervention success, less R$2 per review. The table uses historical late outcomes in place of predicted probabilities to evaluate each queue. No interventions took place. A controlled pilot would need to measure actual success, cost and customer impact.

## How well did the models rank shipments?

I selected logistic regression on March–May validation data. It identified 619 late orders in 1,675 reviews, ahead of XGBoost (583) and random forest (548). Training used only orders whose promised date had passed at each cutoff. Validation also excluded promises still open at the June cutoff.

**June–August test set** · 18,531 shipments · 488 late · 1,854 reviews per model

| Model | Late orders identified | Precision | Recall | ROC AUC | Average precision |
|---|---:|---:|---:|---:|---:|
| Logistic regression (selected) | 185 | 9.98% | 37.91% | 0.7847 | 0.1555 |
| Random forest | 233 | 12.57% | 47.75% | 0.7862 | 0.1855 |
| XGBoost | 207 | 11.17% | 42.42% | 0.7694 | 0.2019 |

The selected model delivered **3.79× lift** over random review. Random forest caught more late shipments on the test set. I kept the validation winner for the simulation to avoid choosing a model using the same results used to evaluate it.

### Why calibration mattered

The late rate fell from 11.54% in validation to 2.63% in testing. For August alone, the model predicted a mean risk of 12.57% against an observed 4.20%. Recalibrating with 7,735 earlier shipments whose promises had matured before August brought the mean to 5.18%. The Brier score fell from 0.04940 to 0.03921, a 20.63% improvement. The highest-risk group still showed overprediction, which matters when pricing an intervention.

![Observed, original and recalibrated delay rates by August priority decile](docs/deciles.png)

## Architecture

~~~mermaid
flowchart TD
    A[Olist orders] --> B[Python cleaning]
    B --> C[Cleaned orders CSV]
    C --> D[PostgreSQL warehouse]
    E[Calendar data] --> D
    D --> F[Model comparison and SHAP]
    F --> G[Calibration and review simulation]
    G --> H[Seller analysis and action plan]
    C --> H
    I[Optional local Ollama] --> H
    C --> J[Power BI import]
    F --> J
    G --> J
    H --> J
~~~

Power BI imports five CSVs into a model with eight tables, including three scenario controls. The report has five pages, 52 visuals and 18 measures. The Windows project uses local file paths and is excluded from version control. The browser snapshot is the portable demo. Its filters and capacity controls can differ from Power BI.

## Run the project

### Quick check from a fresh clone

Use Python 3.12. In PowerShell, run these commands from the repository root.

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m unittest -v test_transit_quality.Regression test_transit_ci
~~~

The four checks cover validation rules and an offline run from synthetic predictions through the seller action plan. They need no private data, PostgreSQL or Ollama.

### Rebuild the separate historical browser report

~~~powershell
python run.py
python report.py
python -m unittest test_pipeline -v
Start-Process .\output\dashboard.html
~~~

This workflow downloads Olist and Open-Meteo data on first use and builds a SQLite replay with a random forest. It requires network access. Its metrics and HTML report are separate from the three-model comparison above.

### Refresh an existing warehouse installation

The advanced workflow assumes an existing cleaned orders file, populated PostgreSQL tables and the external orders view. See [SQL scripts](sql/) and [Python modules](src/). Configure DB_HOST, DB_PORT, DB_NAME, DB_USER and DB_PASSWORD in a local, ignored .env file. Keep credentials out of Git.

~~~powershell
python update_transit.py --offline --no-open
python test_transit_quality.py --db
~~~

The updater reads the existing warehouse and regenerates model results, August risk scores, the seller watchlist and the plan. It does not ingest new raw data. Omit --offline to request a local Ollama draft with llama3.2:3b. Check the printed plan source and review recommendations before acting. Omit --no-open only when the local TransitCSV project is installed, then select **Home → Refresh** in Power BI Desktop.

## Automation

- [Push and pull request checks](.github/workflows/transit-ci.yml) compile Python files, check dependencies and run the offline tests.
- [Monthly replay](.github/workflows/replay.yml) rebuilds the historical report and uploads its outputs as a workflow artifact.
- [Local quality tests](test_transit_quality.py) check the real exports and optionally reconcile order IDs with PostgreSQL. These checks require local data.

## Data and attribution

[Olist Brazilian E-Commerce Public Dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) by Olist, [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The shared Olist-derived data and analytics follow the same terms. Changes include filtering, aggregation, modelling and simulation. The separate replay aggregates [Open-Meteo historical weather](https://open-meteo.com/) by rainfall band under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## About the author

I'm Pratham Verma, a 2025 Computer Science and Engineering graduate from VIT Vellore specialising in Information Security. 

I built Transit as a personal project to explore how an operations team could use delivery predictions to decide which shipments to review first.

[![GitHub profile](https://img.shields.io/badge/GitHub-prathampvv-24292F?logo=github&logoColor=white)](https://github.com/prathampvv)
[![LinkedIn profile](https://img.shields.io/badge/LinkedIn-Pratham%20Verma-0A66C2)](https://www.linkedin.com/in/prathampvv/)
[![Email Pratham](https://img.shields.io/badge/Email-prathampv110%40gmail.com-B3261E?logo=gmail&logoColor=white)](mailto:prathampv110@gmail.com)
