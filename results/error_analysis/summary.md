# Error analysis summary

300 test queries, 77 intents, 3-4 queries per intent. A single query moves one intent's accuracy a lot, so read per-intent figures as pointers, not measurements.

## Variants

| variant | correct | accuracy_% | wrong_label | not_a_label | lost_vs_F16 | gained_vs_F16 | mcnemar_p |
|---|---|---|---|---|---|---|---|
| F16 | 269 | 89.67 | 28 | 3 | 0 | 0 | 1.0 |
| Q8_0 | 271 | 90.33 | 25 | 4 | 0 | 2 | 0.5 |
| Q6_K | 270 | 90.0 | 27 | 3 | 3 | 4 | 1.0 |
| Q5_K_M | 271 | 90.33 | 25 | 4 | 5 | 7 | 0.774 |
| Q4_K_M | 261 | 87.0 | 35 | 4 | 12 | 4 | 0.0768 |
| Q4_K_M_imat | 264 | 88.0 | 32 | 4 | 8 | 3 | 0.227 |
| Q3_K_M | 213 | 71.0 | 62 | 25 | 59 | 3 | 1.72e-14 |
| Q3_K_M_imat | 260 | 86.67 | 35 | 5 | 12 | 3 | 0.0352 |
| Q2_K | 0 | 0.0 | 0 | 300 | 269 | 0 | 2.11e-81 |
| Q2_K_imat | 172 | 57.33 | 36 | 92 | 102 | 5 | 1.38e-24 |

## Calibration

| level | plain_% | calibrated_% | fixed | broken | net | F16_answers_lost_by_plain | of_those_recovered | mcnemar_p |
|---|---|---|---|---|---|---|---|---|
| Q4_K_M | 87.0 | 88.0 | 9 | 6 | 3 | 12 | 7 | 0.607 |
| Q3_K_M | 71.0 | 86.67 | 55 | 8 | 47 | 59 | 53 | 9.76e-10 |
| Q2_K | 0.0 | 57.33 | 172 | 0 | 172 | 269 | 167 | 3.34e-52 |

## Most confused pairs (variants with at least 80% accuracy)

| intent_a | intent_b | errors_per_variant | variants_affected |
|---|---|---|---|
| pending transfer | transfer not received by recipient | 2.0 | 7 |
| declined cash withdrawal | wrong amount of cash received | 1.71 | 7 |
| pending card payment | pending transfer | 1.29 | 7 |
| beneficiary not allowed | failed transfer | 1.14 | 7 |
| cash withdrawal charge | wrong exchange rate for cash withdrawal | 1.14 | 7 |
| card payment fee charged | transfer fee charged | 1.0 | 7 |
| compromised card | lost or stolen card | 1.0 | 7 |
| failed transfer | transfer not received by recipient | 1.0 | 7 |
| pending card payment | transaction charged twice | 1.0 | 7 |
| declined transfer | failed transfer | 1.0 | 7 |

## Hardest intents

| intent | n_queries | accuracy_%_usable_variants | most_confused_with |
|---|---|---|---|
| pending transfer | 4 | 35.7 | transfer not received by recipient |
| failed transfer | 4 | 42.9 | beneficiary not allowed |
| declined transfer | 4 | 50.0 | failed transfer |
| compromised card | 3 | 61.9 | lost or stolen card |
| disposable card limits | 4 | 64.3 | (not a label) |
| pending card payment | 4 | 67.9 | transaction charged twice |
| why verify identity | 4 | 67.9 | unable to verify identity |
| visa or mastercard | 4 | 71.4 | supported cards and currencies |
| wrong exchange rate for cash withdrawal | 4 | 71.4 | cash withdrawal charge |
| automatic top up | 4 | 75.0 | top up limits |

22 queries are wrong in all of: F16, Q8_0, Q6_K, Q5_K_M, Q4_K_M, Q4_K_M_imat, Q3_K_M_imat. See wrong_in_all_usable_variants.csv; check whether their labels are reasonable.
