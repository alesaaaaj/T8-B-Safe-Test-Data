# T8-B Project Package

## Files in this folder
- `src/run_synthea_experiment.py` — Python script used for the test.
- `outputs/` — the four changed patient files, query comparison and results.
- `docs/T8B_Research_Paper_IEEE.pdf` — research paper in easier English.
- `docs/T8B_Defence_Presentation.pptx` — presentation slides.

## Dataset
This project uses the Synthea sample dataset. Download the CSV sample and extract it so that this file exists:

`data/synthea_csv/csv/patients.csv`

The script also reads related CSV files if they are available in the same folder.

## How to run
1. Install Python.
2. Open PowerShell in the project folder.
3. Install the required packages if needed:

`python -m pip install pandas numpy`

4. Run:

`python src\run_synthea_experiment.py`

The script saves the results in the `outputs` folder.

## What we tested
The local run used 1,163 patient rows and 20 queries. We compared masking, pseudonymisation, generalisation and synthetic replacement. We measured k-min, the percentage of unique records, average query error and three basic data checks.

## Main results
- k-min was 1 for every method.
- Synthetic replacement lowered the unique-record rate from 0.60% to 0.26%.
- Pseudonymisation had 0.00% average query error.
- Masking had 2.69% query error.
- Synthetic replacement had 4.56% query error.
- Generalisation had 14.53% query error.
- All methods passed the three basic data checks.

## Important limits
We changed and measured `patients.csv` only, not the full set of related tables. The three checks are simple data checks, not a full application test. Synthea data are artificial, so these results are not real-patient identification rates. A k-min value of 1 means one record is unique under the fields we selected; it does not prove that a real person can be identified.

## Before submission
Check your lecturer's instructions for the required repository and upload location. Include the paper, presentation, source code and output files.
