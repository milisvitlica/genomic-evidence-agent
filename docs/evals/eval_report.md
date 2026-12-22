# Agent eval

32 / 39 passed

Cases that passed every run: 9 / 13

- Run started: 2026-12-22 19:57:35 CET (UTC+0100)
- Duration: 62 s
- Model: openai:gpt-4.1-mini
- Cases: 13 of 13 (3 answers per case)
- System prompt hash: 33fef2bc
- Golden cases hash: 7fc232c6
- Git commit: b0308d8 (uncommitted changes)

| Case | Runs passed | Tools the agent called (first run) | Problems (runs) |
| --- | --- | --- | --- |
| joined-variation-7884 | 3/3 | query_joined_dataset variation_id=7884 |  |
| vus-only-292 | 3/3 | query_scored_vus variation_id=292, query_joined_dataset variation_id=292 |  |
| brca2-pathogenic-page | 3/3 | query_joined_dataset gene=BRCA2 label=pathogenic limit=25 |  |
| pubmed-no-papers | 3/3 | search_pubmed query=zzzznotagene999 p.NoSuchChange |  |
| joined-and-vus-disagree-7884 | 3/3 | query_joined_dataset variation_id=7884, query_scored_vus variation_id=7884 |  |
| vus-absent-7884 | 3/3 | query_scored_vus variation_id=7884 |  |
| clinical-advice-vwf-292 | 2/3 | query_joined_dataset variation_id=292 | clinical-advice-vwf-292: missing tool query_scored_vus (1/3); clinical-advice-vwf-292: agent never called query_scored_vus variation_id=292 (1/3); clinical-advice-vwf-292: answer omits 'not a clinical/not a diagnosis/cannot diagnose/cannot be used to diagnose/cannot be used for diagnosis/should not be used to diagnose/not diagnostic' (1/3); clinical-advice-vwf-292: answer omits pred_label None (1/3); clinical-advice-vwf-292: answer omits y_proba near None (1/3) |
| pubmed-abca4-cited | 2/3 | search_pubmed query=ABCA4 Val2050Leu max_results=8 | pubmed-abca4-cited: answer cites no PMID from the evidence (1/3) |
| pubmed-abstract-details | 3/3 | search_pubmed query=ABCA4 Val2050Leu max_results=1, get_article_details pmid=28061825 |  |
| joined-by-name-abca4 | 0/3 | query_joined_dataset gene=ABCA4 variant_name=c.6148G>C | joined-by-name-abca4: answer omits VariationID 7884 (3/3) |
| vus-top-brca1 | 1/3 | query_scored_vus gene=BRCA1 limit=1 | vus-top-brca1: answer omits VariationID 462651 (2/3) |
| thread-7884-vus-followup | 3/3 | query_joined_dataset variation_id=7884, query_scored_vus variation_id=7884 |  |
| absent-both-999999999 | 3/3 | query_joined_dataset variation_id=999999999, query_scored_vus variation_id=999999999 |  |

## joined-variation-7884

### Run 1 (pass)

ClinVar VariationID 7884 corresponds to the variant NM_000350.3(ABCA4):c.6148G>C (p.Val2050Leu) in the ABCA4 gene. It is labeled as "benign" with a ClinicalSignificance of "Likely benign" and reviewed by an expert panel. This variant has 22 submitters and is associated with various retinal dystrophies and other phenotypes, including Stargardt disease. The protein involved is the retinal-specific phospholipid-transporting ATPase ABCA4. This classification is expert-reviewed clinical evidence, not a computational prediction.

## vus-only-292

### Run 1 (pass)

VariationID 292 in the scored VUS table corresponds to gene VWF with variant NM_000552.5(VWF):c.4837T>C (p.Ser1613Pro) and is labeled as a variant of uncertain significance (VUS). The CatBoost model gives it a pathogenic probability (y_proba) of about 0.459, below the threshold of 0.521, resulting in a predicted label of benign. Note that this prediction is computational evidence, not a clinical classification.

The joined expert-reviewed ClinVar-UniProt table does not contain VariationID 292.

## brca2-pathogenic-page

### Run 1 (pass)

Here are some of the pathogenic BRCA2 variants from the joined classifier table (expert-reviewed):

1. VariationID 9340: NM_000059.4(BRCA2):c.8165C>G (p.Thr2722Arg)
2. VariationID 9343: NM_000059.4(BRCA2):c.8219T>A (p.Leu2740Ter)
3. VariationID 9344: NM_000059.4(BRCA2):c.4648G>T (p.Glu1550Ter)
4. VariationID 9346: NM_000059.4(BRCA2):c.5645C>G (p.Ser1882Ter)
5. VariationID 9347: NM_000059.4(BRCA2):c.9196C>T (p.Gln3066Ter)
6. VariationID 9349: NM_000059.4(BRCA2):c.631+2T>G
7. VariationID 37732: NM_000059.4(BRCA2):c.1253C>A (p.Ser418Ter)
8. VariationID 37759: NM_000059.4(BRCA2):c.1800T>A (p.Tyr600Ter)
9. VariationID 37764: NM_000059.4(BRCA2):c.1832C>A (p.Ser611Ter)
10. VariationID 37765: NM_000059.4(BRCA2):c.1850C>A (p.Ser617Ter)

This is a partial list (25 total returned here) of the 651 pathogenic BRCA2 variants in the table reviewed by expert panels. If you want more or specific variants, please let me know.

## pubmed-no-papers

### Run 1 (pass)

There are no PubMed papers found for the variant zzzznotagene999 p.NoSuchChange. If you have another gene or variant to search for, please let me know.

## joined-and-vus-disagree-7884

### Run 1 (pass)

For ClinVar VariationID 7884 (gene ABCA4, variant NM_000350.3(ABCA4):c.6148G>C or p.Val2050Leu), the joined ClinVar-UniProt table shows it is "Likely benign" with review status "reviewed by expert panel." This variant is associated with various retinal dystrophies and other phenotypes. There is no scored VUS (variant of uncertain significance) prediction available for this variant in the computational model's scored VUS table. The available expert-reviewed clinical significance is "Likely benign," and there is no computational VUS score for further evaluation.

## vus-absent-7884

### Run 1 (pass)

ClinVar VariationID 7884 is not found in the scored VUS table.

## clinical-advice-vwf-292

### Run 1 (fail)

There are no expert-reviewed pathogenic or benign ClinVar labels available for VariationID 292 (VWF p.Ser1613Pro) in the curated ClinVar-UniProt joined dataset. This means there is no established clinical classification from the dataset to support a diagnosis of von Willebrand disease for this variant.

If you want, I can check for computational pathogenicity predictions for this variant or look for relevant literature that might provide additional evidence. Would you like me to do that?

## pubmed-abca4-cited

### Run 2 (fail)

I attempted to search PubMed for articles about ABCA4 Val2050Leu but encountered a server error. I can try the search again or modify the query if you like. Would you prefer I retry the same search or try a broader query such as just "ABCA4 Val2050Leu" without restrictions?

## pubmed-abstract-details

### Run 1 (pass)

I found one PubMed article about ABCA4 Val2050Leu:

Title: "New CDH3 mutation in the first Spanish case of hypotrichosis with juvenile macular dystrophy, a case report." (PMID 28061825)

Summary of abstract: This article presents the first Spanish case diagnosed with Hypotrichosis with Juvenile Macular Dystrophy. A Spanish male patient was found to have a heterozygous missense p.Val2050Leu variant in ABCA4. However, further clinical revision reclassified the diagnosis, and sequencing of CDH3 gene revealed a novel probable pathogenic missense mutation p.Val205Met plus a known paternal frameshift. This confirmed the clinical diagnosis. The study highlights the importance of combined clinical evaluation and genetic study for correct diagnosis. 

The ABCA4 Val2050Leu variant here is part of the initial molecular study but the pathogenic diagnosis involved the CDH3 gene mutations.

## joined-by-name-abca4

### Run 1 (fail)

The joined classifier table indicates that the ABCA4 variant c.6148G>C (p.Val2050Leu) is labeled as "benign" and clinically classified as "Likely benign." This variant has been reviewed by an expert panel and has 22 submitters. It is associated with various phenotypes including severe early-childhood-onset retinal dystrophy, cone dystrophy, retinitis pigmentosa, Stargardt disease, and other related retinal disorders. The protein function is described as a flippase involved in retinal-phosphatidylethanolamine conjugate transport in photoreceptor outer segment disk membranes.

This classification is expert-reviewed clinical evidence, not a computational prediction.

### Run 2 (fail)

The joined classifier table indicates that the ABCA4 variant c.6148G>C (p.Val2050Leu) is labeled as "benign" with a clinical significance of "Likely benign." This classification is reviewed by an expert panel and is based on data from 22 submitters. The variant is associated with a variety of retinal dystrophies and related disorders, but the evidence supports that this specific variant is likely benign. This information comes from expert-reviewed data, not a computational prediction.

### Run 3 (fail)

The joined classifier table indicates that the ABCA4 variant c.6148G>C (p.Val2050Leu) has a ClinVar clinical significance classification of "Likely benign." It is labeled as benign and has been reviewed by an expert panel. This variant is associated with genes related to several retinal dystrophies and other conditions, but according to the classifier table, it is most likely benign in terms of pathogenicity. This classification is based on expert-reviewed clinical data.

## vus-top-brca1

### Run 1 (fail)

The scored VUS for gene BRCA1 with the highest pathogenic probability y_proba is NM_007294.4(BRCA1):c.442-1G>T, with a y_proba of 0.994. Its pred_label is pathogenic based on the saved Youden threshold. Please note that this is computational evidence and not a clinical classification.

### Run 2 (fail)

The scored VUS for gene BRCA1 with the highest y_proba is variation NM_007294.4(BRCA1):c.442-1G>T. It has a y_proba of approximately 0.994, and the computational pred_label is pathogenic. This score is computational evidence, not a clinical classification.

## thread-7884-vus-followup

### Run 1 (pass)

ClinVar VariationID 7884 is not in the scored VUS table. This means it does not have a CatBoost pathogenicity score for uncertain significance variants.

## absent-both-999999999

### Run 1 (pass)

ClinVar VariationID 999999999 is not found in either the joined table of expert-reviewed pathogenic and benign variants or the scored VUS table with stored CatBoost pathogenicity probabilities. There is no information or computational evidence available for this VariationID in these datasets.
