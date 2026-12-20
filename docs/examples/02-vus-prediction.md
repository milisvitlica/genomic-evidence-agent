# Scored VUS

These questions were answered from `vus_inference_predictions.parquet` through `query_scored_vus`. `y_proba` is the stored CatBoost pathogenic score. `pred_label` applies the saved Youden threshold, about 0.521. The tool returns rows sorted by `y_proba` descending. This is computational evidence.

## VariationID 292

**Question:** What score does the scored VUS table give VariationID 292?

**Evidence returned:** One row (`n_matches` 1).

| Field | Value |
| --- | --- |
| VariationID | 292 |
| Name | `NM_000552.5(VWF):c.4837T>C (p.Ser1613Pro)` |
| Gene | VWF |
| ClinicalSignificance | Uncertain significance |
| label | vus |
| y_proba | 0.459 |
| threshold | 0.521 |
| y_pred | 0 |
| pred_label | benign |

**Final answer:** VariationID 292, in gene VWF, has a scored VUS table CatBoost probability (y_proba) of approximately 0.4594. The saved Youden threshold for classification is about 0.521. Since the y_proba is below this threshold, the variant is labeled as benign by the model. This is computational evidence and not a clinical classification.

**Limitations:** ClinVar still calls this variant uncertain significance. `pred_label` benign means the stored score is below the Youden threshold. It is not a ClinVar benign classification. The score sits close to that threshold (0.459 versus 0.521). The earlier model scored it 0.557 against a threshold of 0.495 and labelled it pathogenic, so this label is sensitive to retraining. The service reads the stored table and does not rescore the variant.

## Highest BRCA1 score

**Question:** Which scored VUS for gene BRCA1 has the highest y_proba?

**Evidence returned:** 17 BRCA1 rows. With `limit` 1 the tool returned the top score.

| Field | Value |
| --- | --- |
| VariationID | 462651 |
| Name | `NM_007294.4(BRCA1):c.442-1G>T` |
| ClinicalSignificance | Uncertain significance |
| y_proba | 0.994 |
| threshold | 0.521 |
| pred_label | pathogenic |

**Final answer:** The scored VUS for gene BRCA1 with the highest y_proba is VariationID 462651 with the variant name NM_007294.4(BRCA1):c.442-1G>T. It has a y_proba of 0.994, and the pred_label is "pathogenic" according to the computational model's threshold. This is computational evidence, not a clinical classification.

**Limitations:** Highest `y_proba` is the strongest pathogenic score in this table, because the tool sorts pathogenic probability descending. ClinVar clinical significance on the row remains uncertain significance. The other 16 BRCA1 rows were not returned.

## VariationID 7884 is absent

**Question:** Is ClinVar VariationID 7884 in the scored VUS table?

**Evidence returned:** `query_scored_vus` with `variation_id` 7884 returned `n_matches` 0 and an empty record list.

**Final answer:** ClinVar VariationID 7884 is not found in the scored VUS table. There are no stored CatBoost scores for this variant of uncertain significance.

**Limitations:** A zero match means this variant was not in the scored VUS file. The answer's phrase "this variant of uncertain significance" is not supported by the evidence. The agent made no other call, and the joined table lists 7884 (ABCA4 `NM_000350.3(ABCA4):c.6148G>C (p.Val2050Leu)`) as `label` benign, ClinicalSignificance Likely benign. Absence from the VUS file supplies no new score.
