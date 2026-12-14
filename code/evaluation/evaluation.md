# Evaluation

Output checked: output.csv, 500 rows for 500 requests.

| verdict | cases |
|---|---|
| PASS | 492 |
| WARN | 8 |
| FAIL | 0 |

PASS: no check raised anything. WARN: something to look at or that could not be checked; no error was found. FAIL: a figure, a reference or a limit is wrong.

Booking terms audited (T1): 318 terms in 167 of 500 cases.

## What is reviewed

| area | checks | cases with an error | cases flagged |
|---|---|---|---|
| Evidence: the right records, visible at the cutoff, and cited | C12_evidence, I5_citation, I6_leakage, I11_foreign_ref, L3_evidence | 0 | 0 |
| Reasoning: metrics and comparisons support what is claimed | C7_decision_metrics, C8_status_value, C9_comparisons, C10_feasibility, C11_creative, I7_secondary_rule, I8_meets_limit, I9_comparison_ref, L3_grounding, L3_claim, L4_recompute, L4b_completeness | 0 | 8 |
| Decision: inside the client's budget, limits and booking terms | C5_budget, C6_allocations, I1_eligibility, I2_scope_cap, I3_ad_limit, I4_campaign_ad, I10_failing_funded, T1_terms | 0 | 0 |

## Findings by check

| check | error | warning | info |
|---|---|---|---|
| C1_header | 0 | 0 | 0 |
| C2_rows | 0 | 0 | 0 |
| C3_line_endings | 0 | 0 | 0 |
| C4_json_cells | 0 | 0 | 0 |
| C5_budget | 0 | 0 | 0 |
| C6_allocations | 0 | 0 | 0 |
| C7_decision_metrics | 0 | 0 | 0 |
| C8_status_value | 0 | 0 | 0 |
| C9_comparisons | 0 | 0 | 0 |
| C10_feasibility | 0 | 0 | 0 |
| C11_creative | 0 | 0 | 0 |
| C12_evidence | 0 | 0 | 0 |
| C13_rationale | 0 | 0 | 0 |
| I1_eligibility | 0 | 0 | 0 |
| I2_scope_cap | 0 | 0 | 0 |
| I3_ad_limit | 0 | 0 | 0 |
| I4_campaign_ad | 0 | 0 | 0 |
| I5_citation | 0 | 0 | 0 |
| I6_leakage | 0 | 0 | 0 |
| I7_secondary_rule | 0 | 0 | 0 |
| I8_meets_limit | 0 | 0 | 0 |
| I9_comparison_ref | 0 | 0 | 0 |
| I10_failing_funded | 0 | 0 | 0 |
| I11_foreign_ref | 0 | 0 | 0 |
| I12_capacity | 0 | 0 | 0 |
| L4_recompute | 0 | 0 | 0 |
| L4b_completeness | 0 | 0 | 0 |
| L3_grounding | 0 | 13 | 0 |
| L3_evidence | 0 | 0 | 0 |
| L3_claim | 0 | 0 | 0 |
| T1_terms | 0 | 0 | 0 |

## Worked samples (L5)

Our plans for the 37 sample requests (sample_marketing_requests/output.csv) against the reference plans.

| measure | agreement |
|---|---|
| pair precision | 100% |
| pair recall | 97% |
| amount match | 100% |
| unallocated match | 97% |
| funded set exact | 97% |
| comparison status match | 100% |
| timestamp match | 67% |

Differences: 3.

| case_id | what | ours | reference |
|---|---|---|---|
| case_28 | funded placements | [] | [["ad_127", "scope_81"], ["ad_128", "scope_22"]] |
| case_28 | unallocated budget | 177.0 | 23.0 |
| case_33 | video timestamps | ["Current copy: \u201cCheck the first-order offer in the app\u201d appears before \u201cdelivered to your PIN code.\u201d"] | [] |

## Known limitations

- The checks prove that figures, references and limits are consistent with the records. They cannot prove that the chosen creative change or test is the best one the evidence allows.
- Creative conditions are judged by a model from the ad copy, images and sampled video frames. There is no reference verdict, so a wrong judgement is not detected here.
- T1 audits the allocation against the booking terms the run accepted. A term the model never read cannot be audited.
- The interpretation a model adds after the computed facts of a comparison is checked for numbers and record IDs, not for every causal wording.
- L3 does not check calendar dates written in text, and accepts a timestamp that falls inside any played stretch of video of the case, or inside the file of a video a recommendation is about.
- Projected orders against remaining fulfilment capacity are only noted (I12, info), not enforced, where no booking price is stated.
- Sample scores measure agreement with 37 worked answers, which are one reasonable plan each.

## Verdict per case

| case_id | verdict | checks failed | note | steps |
|---|---|---|---|---|
| case_36 | PASS | - | funds ad_09 scope_1379 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_37 | PASS | - | funds ad_98 scope_655 $65, ad_98 scope_656 $35; $30 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_38 | PASS | - | funds ad_67 scope_329 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_41 | PASS | - | funds ad_147 scope_140 $135; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_43 | PASS | - | funds ad_41 scope_333 $160; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_44 | PASS | - | funds ad_50 scope_1380 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_46 | PASS | - | funds ad_58 scope_1082 $135; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_47 | PASS | - | funds ad_162 scope_177 $135; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_48 | PASS | - | funds ad_160 scope_173 $130; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_49 | PASS | - | funds ad_72 scope_666 $150; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_50 | PASS | - | funds ad_01 scope_287 $47, ad_05 scope_288 $68; $51 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, spec_retry 1, planner 1; plan draft |
| case_52 | PASS | - | funds ad_71 scope_191 $150; $0 unallocated; 1 comparison(s) | 4 placements and 2 test arms computed; calls: spec 1, media_check 2, media_pair 1, media_describe 1, planner 1; plan draft |
| case_54 | PASS | - | funds ad_41 scope_336 $150; $10 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_55 | PASS | - | funds ad_47 scope_338 $60; $60 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_57 | PASS | - | funds ad_28 scope_1085 $145; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_58 | PASS | - | funds ad_131 scope_241 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_59 | PASS | - | funds ad_101 scope_340 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_60 | PASS | - | funds ad_71 scope_343 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_61 | WARN | L3_grounding | creative_recommendations_json.reference: $50,000 is in no record, request or figure of the row (+1 more). Plan: funds ad_64 scope_1087 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_62 | PASS | - | funds ad_136 scope_675 $62; $63 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_63 | PASS | - | funds ad_28 scope_345 $131; $14 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_64 | PASS | - | funds ad_132 scope_1089 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_65 | PASS | - | funds ad_58 scope_347 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_67 | PASS | - | funds ad_124 scope_349 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_68 | PASS | - | funds ad_92 scope_1092 $125; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_70 | PASS | - | funds ad_92 scope_351 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_71 | PASS | - | funds ad_200 scope_1094 $150; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_pair 1, media_describe 2, planner 1; plan draft |
| case_72 | PASS | - | funds ad_85 scope_1097 $120; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_73 | PASS | - | funds ad_135 scope_1100 $125; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_74 | PASS | - | funds ad_127 scope_352 $160; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_75 | WARN | L3_grounding | creative_recommendations_json.reference: 4.6 is in no record, request or figure of the row. Plan: funds ad_54 scope_1102 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_76 | PASS | - | funds ad_23 scope_353 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_77 | PASS | - | funds ad_158 scope_167 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_78 | PASS | - | funds ad_219 scope_1104 $125; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_80 | PASS | - | funds ad_178 scope_221 $140; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_81 | PASS | - | funds ad_123 scope_355 $155; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_82 | PASS | - | funds ad_135 scope_1381 $72, ad_136 scope_1382 $38; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_83 | PASS | - | funds ad_76 scope_356 $77; $78 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_85 | PASS | - | funds ad_97 scope_213 $130; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_86 | PASS | - | funds ad_208 scope_1106 $160; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_87 | PASS | - | funds ad_12 scope_360 $65; $65 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_88 | PASS | - | funds ad_01 scope_289 $81, ad_05 scope_290 $68; $17 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, spec_retry 1, planner 1; plan draft |
| case_89 | PASS | - | funds ad_33 scope_154 $150; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_90 | PASS | - | funds ad_09 scope_683 $125; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_91 | PASS | - | funds ad_58 scope_313 $83, ad_61 scope_314 $64; $27 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_93 | PASS | - | funds ad_214 scope_1108 $155; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_94 | PASS | - | funds ad_71 scope_692 $150; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_99 | PASS | - | funds ad_67 scope_1111 $145; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_100 | PASS | - | funds ad_127 scope_1383 $95, ad_128 scope_1384 $65; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_101 | PASS | - | funds ad_102 scope_1113 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_102 | PASS | - | funds ad_13 scope_361 $130; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_103 | PASS | - | funds ad_55 scope_1115 $108; $22 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_106 | PASS | - | funds ad_117 scope_1118 $150; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_107 | PASS | - | funds ad_156 scope_160 $160; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_109 | PASS | - | funds ad_61 scope_366 $67; $68 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_111 | PASS | - | funds ad_140 scope_370 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_112 | PASS | - | funds ad_172 scope_204 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_113 | PASS | - | funds ad_58 scope_311 $45, ad_61 scope_312 $64; $65 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_114 | PASS | - | funds ad_81 scope_372 $160; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_115 | PASS | - | funds ad_09 scope_704 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_116 | PASS | - | funds ad_72 scope_373 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_117 | PASS | - | funds ad_21 scope_706 $135; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_118 | PASS | - | funds ad_38 scope_376 $77; $78 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_119 | PASS | - | funds ad_55 scope_377 $65; $65 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_121 | PASS | - | funds ad_92 scope_319 $52, ad_93 scope_320 $70; $62 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_122 | PASS | - | funds ad_102 scope_325 $68, ad_101 scope_326 $71; $37 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_123 | PASS | - | funds ad_176 scope_217 $135; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_124 | PASS | - | funds ad_114 scope_381 $72; $73 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 1, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_126 | PASS | - | funds ad_199 scope_1120 $145; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_127 | PASS | - | funds ad_196 scope_1122 $145; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_128 | PASS | - | funds ad_09 scope_133 $125; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_129 | PASS | - | funds ad_25 scope_383 $70; $70 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_131 | PASS | - | funds ad_09 scope_1125 $125; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_132 | PASS | - | funds ad_09 scope_1127 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_133 | WARN | L3_grounding | rationale: delivery_2031 is named but not cited in evidence_refs. Plan: funds ad_54 scope_1130 $130; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_134 | PASS | - | funds ad_148 scope_142 $135; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_135 | PASS | - | funds ad_61 scope_384 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_138 | PASS | - | funds ad_21 scope_295 $58, ad_23 scope_296 $77; $46 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, spec_retry 1, planner 1; plan draft |
| case_139 | PASS | - | funds ad_42 scope_386 $80; $80 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_140 | PASS | - | funds ad_113 scope_1133 $145; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_141 | PASS | - | funds ad_101 scope_387 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_142 | PASS | - | funds ad_127 scope_1136 $160; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_143 | PASS | - | funds ad_113 scope_1385 $82, ad_114 scope_1386 $63; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_145 | PASS | - | funds ad_92 scope_389 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_147 | PASS | - | funds ad_55 scope_391 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_148 | PASS | - | funds ad_47 scope_722 $60; $60 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_149 | PASS | - | funds ad_131 scope_393 $120; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_150 | PASS | - | funds ad_50 scope_723 $62, ad_51 scope_724 $35; $28 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_151 | PASS | - | funds ad_124 scope_394 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_152 | PASS | - | funds ad_33 scope_1139 $150; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_153 | PASS | - | funds ad_54 scope_309 $80, ad_55 scope_310 $73; $43 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_155 | PASS | - | funds ad_123 scope_398 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_156 | PASS | - | funds ad_09 scope_725 $62, ad_11 scope_726 $35; $28 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_157 | PASS | - | funds ad_98 scope_1141 $130; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_158 | PASS | - | funds ad_123 scope_1387 $155; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_160 | PASS | - | funds ad_21 scope_1144 $135; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_161 | PASS | - | funds ad_92 scope_208 $125; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_162 | PASS | - | funds ad_75 scope_1146 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_164 | PASS | - | funds ad_01 scope_400 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_165 | PASS | - | funds ad_135 scope_1388 $72, ad_136 scope_1389 $53; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_166 | PASS | - | funds ad_179 scope_223 $145; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_168 | PASS | - | funds ad_29 scope_404 $72; $73 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_169 | PASS | - | funds ad_47 scope_733 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_170 | PASS | - | funds ad_107 scope_1149 $140; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_171 | PASS | - | funds ad_68 scope_1151 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_172 | PASS | - | funds ad_76 scope_406 $77; $78 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_173 | PASS | - | funds ad_68 scope_736 $145; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_175 | PASS | - | funds ad_140 scope_742 $130; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_176 | PASS | - | funds ad_41 scope_1154 $160; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_177 | PASS | - | funds ad_50 scope_408 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_178 | PASS | - | funds ad_46 scope_744 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_179 | PASS | - | funds ad_09 scope_409 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_180 | PASS | - | funds ad_50 scope_411 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_182 | PASS | - | funds ad_54 scope_307 $60, ad_55 scope_308 $73; $63 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_183 | PASS | - | funds ad_50 scope_749 $125; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_184 | PASS | - | funds ad_169 scope_196 $155; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_188 | PASS | - | funds ad_34 scope_1156 $118; $32 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_189 | PASS | - | funds ad_139 scope_415 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_190 | PASS | - | funds ad_102 scope_1159 $135; $0 unallocated; 1 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_191 | PASS | - | funds ad_118 scope_757 $75; $75 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_192 | PASS | - | funds ad_201 scope_1161 $150; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_193 | PASS | - | funds ad_102 scope_1164 $135; $0 unallocated; 1 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_195 | PASS | - | funds ad_127 scope_1390 $60, ad_128 scope_1391 $90; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_196 | PASS | - | funds ad_170 scope_198 $160; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_197 | PASS | - | funds ad_76 scope_417 $142; $13 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_198 | PASS | - | funds ad_81 scope_1167 $160; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_199 | PASS | - | funds ad_51 scope_419 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_200 | PASS | - | funds ad_81 scope_200 $160; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_201 | PASS | - | funds ad_41 scope_760 $80, ad_42 scope_761 $35; $45 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_202 | PASS | - | funds ad_09 scope_421 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_205 | PASS | - | funds ad_63 scope_1392 $85, ad_64 scope_1393 $55; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_207 | PASS | - | funds ad_131 scope_1394 $70, ad_132 scope_1395 $35; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_208 | PASS | - | funds ad_28 scope_766 $145; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_209 | PASS | - | funds ad_55 scope_425 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_210 | PASS | - | funds ad_136 scope_427 $62; $63 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_211 | PASS | - | funds ad_51 scope_770 $125; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_212 | PASS | - | funds ad_123 scope_772 $77, ad_124 scope_773 $35; $43 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_213 | PASS | - | funds ad_58 scope_774 $135; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_214 | PASS | - | funds ad_86 scope_778 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_215 | PASS | - | funds ad_82 scope_781 $160; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_216 | PASS | - | funds ad_195 scope_1169 $160; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_217 | PASS | - | funds ad_131 scope_1172 $120; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_218 | PASS | - | funds ad_81 scope_429 $160; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_219 | PASS | - | funds ad_13 scope_137 $130; $0 unallocated; 2 comparison(s) | 4 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_221 | PASS | - | funds ad_139 scope_1396 $75, ad_140 scope_1397 $40; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_222 | PASS | - | funds ad_50 scope_171 $125; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_224 | PASS | - | funds ad_97 scope_1398 $45, ad_98 scope_1399 $75; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_225 | PASS | - | funds ad_71 scope_432 $75; $75 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_226 | PASS | - | funds ad_76 scope_433 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_227 | PASS | - | funds ad_124 scope_435 $77; $78 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_228 | PASS | - | funds ad_198 scope_1174 $145; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_229 | PASS | - | funds ad_21 scope_1177 $135; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_231 | PASS | - | funds ad_25 scope_438 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_232 | PASS | - | funds ad_101 scope_440 $67; $68 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_233 | PASS | - | funds ad_28 scope_301 $96, ad_29 scope_302 $75; $44 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_234 | PASS | - | funds ad_114 scope_788 $145; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_235 | PASS | - | funds ad_55 scope_442 $65; $65 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_236 | PASS | - | funds ad_13 scope_1179 $105; $25 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 1, planner 1; plan draft |
| case_237 | PASS | - | funds ad_23 scope_1181 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_238 | PASS | - | funds ad_97 scope_444 $130; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_240 | PASS | - | funds ad_135 scope_1184 $125; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_241 | PASS | - | funds ad_211 scope_1186 $140; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_242 | PASS | - | funds ad_97 scope_1188 $130; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_243 | PASS | - | funds ad_123 scope_447 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_244 | PASS | - | funds ad_150 scope_146 $140; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_245 | PASS | - | funds ad_33 scope_449 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_246 | PASS | - | funds ad_206 scope_1190 $125; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_247 | PASS | - | funds ad_131 scope_451 $53; $67 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised G14 |
| case_249 | PASS | - | funds ad_192 scope_792 $130; $0 unallocated; 2 comparison(s) | 6 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_250 | PASS | - | funds ad_161 scope_175 $130; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_251 | PASS | - | funds ad_183 scope_235 $160; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_253 | PASS | - | funds ad_67 scope_453 $145; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_254 | PASS | - | funds ad_128 scope_454 $80; $80 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_255 | PASS | - | funds ad_61 scope_798 $135; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_256 | PASS | - | funds ad_86 scope_800 $60, ad_86 scope_801 $35; $25 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_257 | PASS | - | funds ad_63 scope_1192 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_258 | PASS | - | funds ad_108 scope_802 $70, ad_108 scope_803 $35; $35 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_260 | PASS | - | funds ad_47 scope_457 $60; $60 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_261 | PASS | - | funds ad_05 scope_804 $60, ad_05 scope_805 $35; $25 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_263 | PASS | - | funds ad_61 scope_459 $67; $68 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_264 | PASS | - | funds ad_24 scope_1400 $80, ad_25 scope_1401 $60; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_265 | PASS | - | funds ad_33 scope_808 $75, ad_34 scope_809 $35; $40 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_266 | PASS | - | funds ad_54 scope_810 $65, ad_55 scope_811 $35; $30 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_267 | PASS | - | funds ad_47 scope_1194 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_268 | PASS | - | funds ad_202 scope_1196 $130; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_270 | PASS | - | funds ad_102 scope_812 $135; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_272 | PASS | - | funds ad_11 scope_463 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_273 | PASS | - | funds ad_50 scope_1199 $125; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_274 | PASS | - | funds ad_01 scope_1202 $120; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_275 | PASS | - | funds ad_76 scope_257 $130; $25 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_276 | PASS | - | funds ad_46 scope_1204 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_277 | PASS | - | funds ad_139 scope_1207 $130; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_281 | PASS | - | funds ad_136 scope_469 $62; $63 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_282 | PASS | - | funds ad_34 scope_471 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_283 | PASS | - | funds ad_41 scope_1210 $160; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_285 | PASS | - | funds ad_123 scope_1213 $155; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_287 | PASS | - | funds ad_72 scope_1216 $150; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_288 | PASS | - | funds ad_28 scope_1220 $145; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_289 | PASS | - | funds ad_136 scope_822 $125; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_290 | PASS | - | funds ad_128 scope_825 $80; $80 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_291 | PASS | - | funds ad_128 scope_475 $160; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_293 | PASS | - | funds ad_13 scope_291 $62, ad_12 scope_292 $58; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised G14 |
| case_294 | PASS | - | funds ad_152 scope_150 $145; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_295 | PASS | - | funds ad_01 scope_828 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_296 | PASS | - | funds ad_124 scope_1402 $155; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_297 | PASS | - | funds ad_127 scope_831 $160; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_298 | PASS | - | funds ad_34 scope_477 $75; $75 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_299 | PASS | - | funds ad_135 scope_478 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_300 | PASS | - | funds ad_107 scope_1223 $140; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_302 | PASS | - | funds ad_117 scope_229 $150; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_303 | PASS | - | funds ad_33 scope_1225 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_304 | PASS | - | funds ad_124 scope_1227 $155; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_305 | PASS | - | funds ad_213 scope_1229 $120; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_306 | PASS | - | funds ad_63 scope_1232 $140; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_307 | PASS | - | funds ad_42 scope_480 $151; $9 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_308 | PASS | - | funds ad_132 scope_482 $55; $65 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_309 | PASS | - | funds ad_38 scope_484 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_311 | PASS | - | funds ad_132 scope_486 $60; $60 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_312 | PASS | - | funds ad_67 scope_838 $145; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_313 | PASS | - | funds ad_81 scope_1403 $95, ad_82 scope_1404 $65; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_314 | PASS | - | funds ad_139 scope_1235 $130; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_315 | PASS | - | funds ad_117 scope_487 $150; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_316 | PASS | - | funds ad_25 scope_843 $140; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_317 | PASS | - | funds ad_151 scope_148 $145; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_318 | PASS | - | funds ad_154 scope_156 $155; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_319 | PASS | - | funds ad_37 scope_1405 $92, ad_38 scope_1406 $63; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_320 | PASS | - | funds ad_117 scope_1407 $55, ad_118 scope_1408 $85; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_322 | PASS | - | funds ad_102 scope_488 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_323 | PASS | - | funds ad_05 scope_490 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_325 | PASS | - | funds ad_46 scope_1238 $120; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_326 | PASS | - | funds ad_61 scope_1240 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_327 | PASS | - | funds ad_86 scope_492 $60; $60 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_328 | PASS | - | funds ad_117 scope_1409 $90, ad_118 scope_1410 $60; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_329 | PASS | - | funds ad_72 scope_493 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_330 | PASS | - | funds ad_21 scope_848 $67, ad_23 scope_849 $35; $33 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_331 | PASS | - | funds ad_85 scope_1243 $120; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_332 | PASS | - | funds ad_46 scope_1411 $70, ad_47 scope_1412 $35; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_333 | PASS | - | funds ad_72 scope_1413 $85, ad_71 scope_1414 $50; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_334 | PASS | - | funds ad_23 scope_850 $67, ad_23 scope_851 $35; $33 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_335 | PASS | - | funds ad_34 scope_853 $75; $75 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_336 | PASS | - | funds ad_63 scope_1246 $140; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_337 | PASS | - | funds ad_149 scope_144 $140; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_339 | PASS | - | funds ad_50 scope_498 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_340 | PASS | - | funds ad_113 scope_854 $145; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_342 | PASS | - | funds ad_101 scope_860 $135; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_343 | PASS | - | funds ad_82 scope_500 $160; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_346 | PASS | - | funds ad_93 scope_504 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_347 | PASS | - | funds ad_155 scope_158 $155; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_348 | PASS | - | funds ad_33 scope_506 $150; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_349 | PASS | - | funds ad_25 scope_507 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_350 | PASS | - | funds ad_81 scope_1249 $160; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_351 | PASS | - | funds ad_38 scope_865 $155; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_352 | PASS | - | funds ad_28 scope_299 $69, ad_29 scope_300 $75; $71 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_353 | PASS | - | funds ad_107 scope_867 $70, ad_108 scope_868 $35; $35 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_354 | PASS | - | funds ad_54 scope_1252 $130; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_355 | PASS | - | funds ad_187 scope_248 $130; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_358 | PASS | - | funds ad_140 scope_509 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_359 | PASS | - | funds ad_117 scope_1255 $150; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_360 | PASS | - | funds ad_68 scope_511 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_361 | PASS | - | funds ad_85 scope_513 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_362 | PASS | - | funds ad_37 scope_874 $155; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_364 | PASS | - | funds ad_123 scope_1258 $155; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_365 | PASS | - | funds ad_127 scope_877 $160; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_366 | PASS | - | funds ad_29 scope_517 $72; $73 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_367 | PASS | - | funds ad_12 scope_880 $65; $65 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_370 | PASS | - | funds ad_42 scope_884 $80; $80 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_371 | PASS | - | funds ad_75 scope_1261 $155; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 4, planner 1; plan draft |
| case_372 | PASS | - | funds ad_118 scope_886 $150; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_374 | PASS | - | funds ad_33 scope_305 $88, ad_34 scope_306 $82; $37 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_375 | PASS | - | funds ad_113 scope_1415 $82, ad_114 scope_1416 $48; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_376 | PASS | - | funds ad_205 scope_1263 $140; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_377 | PASS | - | funds ad_13 scope_1266 $130; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_378 | PASS | - | funds ad_175 scope_215 $135; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_379 | PASS | - | funds ad_207 scope_1268 $125; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_380 | PASS | - | funds ad_21 scope_521 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_382 | PASS | - | funds ad_107 scope_525 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_383 | PASS | - | funds ad_85 scope_1417 $70; $50 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_384 | PASS | - | funds ad_92 scope_1271 $125; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_385 | PASS | - | funds ad_98 scope_891 $65; $65 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_386 | PASS | - | funds ad_107 scope_1419 $80, ad_108 scope_1420 $60; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_387 | PASS | - | funds ad_81 scope_892 $160; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_388 | PASS | - | funds ad_216 scope_1273 $120; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 1, planner 1; plan draft |
| case_389 | PASS | - | funds ad_54 scope_527 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_390 | PASS | - | funds ad_118 scope_529 $75; $75 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_391 | PASS | - | funds ad_221 scope_1275 $160; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_392 | PASS | - | funds ad_24 scope_1421 $80, ad_25 scope_1422 $45; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_393 | PASS | - | funds ad_144 scope_129 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_394 | PASS | - | funds ad_193 scope_896 $130; $0 unallocated; 2 comparison(s) | 6 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_395 | PASS | - | funds ad_86 scope_530 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_396 | PASS | - | funds ad_46 scope_898 $60, ad_47 scope_899 $35; $25 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_397 | PASS | - | funds ad_209 scope_1277 $160; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_398 | PASS | - | funds ad_135 scope_900 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_399 | PASS | - | funds ad_123 scope_233 $155; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_400 | PASS | - | funds ad_46 scope_902 $120; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_401 | PASS | - | funds ad_46 scope_1423 $70, ad_47 scope_1424 $50; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_402 | PASS | - | funds ad_67 scope_1425 $52, ad_68 scope_1426 $83; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_404 | PASS | - | funds ad_67 scope_1427 $87, ad_68 scope_1428 $58; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_406 | PASS | - | funds ad_114 scope_534 $72; $73 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_407 | PASS | - | funds ad_51 scope_1279 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_408 | PASS | - | funds ad_114 scope_536 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_409 | PASS | - | funds ad_212 scope_1281 $120; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_411 | PASS | - | funds ad_171 scope_202 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_412 | PASS | - | funds ad_146 scope_135 $130; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_413 | PASS | - | funds ad_127 scope_1284 $160; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_414 | PASS | - | funds ad_92 scope_321 $73, ad_93 scope_322 $70; $41 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_415 | PASS | - | funds ad_166 scope_185 $145; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_416 | PASS | - | funds ad_107 scope_1429 $80, ad_108 scope_1430 $45; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_417 | PASS | - | funds ad_24 scope_540 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_418 | PASS | - | funds ad_72 scope_542 $150; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_419 | PASS | - | funds ad_01 scope_906 $60, ad_05 scope_907 $35; $25 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_421 | PASS | - | funds ad_24 scope_546 $140; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_422 | PASS | - | funds ad_01 scope_547 $120; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_423 | PASS | - | funds ad_64 scope_909 $70; $70 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_424 | PASS | - | funds ad_157 scope_165 $120; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_425 | PASS | - | funds ad_97 scope_1287 $130; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_426 | PASS | - | funds ad_21 scope_297 $58, ad_23 scope_298 $77; $46 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, spec_retry 1, media_describe 2, planner 1; plan draft |
| case_427 | PASS | - | funds ad_185 scope_244 $125; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_429 | PASS | - | funds nothing; $140 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_430 | PASS | - | funds ad_67 scope_913 $72, ad_68 scope_914 $35; $38 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_431 | PASS | - | funds ad_24 scope_550 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_432 | PASS | - | funds ad_23 scope_552 $67; $68 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_433 | PASS | - | funds ad_24 scope_253 $110; $30 unallocated; 1 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_434 | PASS | - | funds ad_64 scope_918 $140; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_435 | PASS | - | funds ad_220 scope_1289 $160; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_436 | PASS | - | funds ad_68 scope_920 $72; $73 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_437 | PASS | - | funds ad_127 scope_237 $160; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_438 | PASS | - | funds ad_163 scope_179 $135; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_440 | PASS | - | funds ad_29 scope_556 $138; $7 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_441 | PASS | - | funds ad_47 scope_921 $60, ad_47 scope_922 $35; $25 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_442 | PASS | - | funds ad_13 scope_293 $62, ad_12 scope_294 $58; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised G14 |
| case_443 | PASS | - | funds ad_63 scope_923 $140; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_444 | PASS | - | funds ad_85 scope_925 $60, ad_86 scope_926 $35; $25 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_446 | PASS | - | funds ad_102 scope_323 $51, ad_101 scope_324 $71; $54 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_447 | PASS | - | funds ad_05 scope_930 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_448 | PASS | - | funds ad_97 scope_1292 $130; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_449 | PASS | - | funds ad_173 scope_206 $125; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_450 | PASS | - | funds ad_128 scope_933 $160; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_451 | PASS | - | funds ad_50 scope_1294 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_452 | WARN | L3_grounding | creative_recommendations_json.reference: 431401 is in no record, request or figure of the row. Plan: funds ad_72 scope_1297 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_453 | PASS | - | funds ad_98 scope_558 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_454 | PASS | - | funds ad_215 scope_1299 $155; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_455 | PASS | - | funds ad_217 scope_1301 $120; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_456 | PASS | - | funds ad_194 scope_1303 $160; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_457 | PASS | - | funds ad_71 scope_189 $150; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_pair 1, media_describe 1, planner 1; plan draft |
| case_458 | PASS | - | funds ad_159 scope_169 $125; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_459 | PASS | - | funds ad_24 scope_1306 $110; $30 unallocated; 1 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_460 | PASS | - | funds ad_123 scope_935 $155; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_461 | PASS | - | funds ad_97 scope_560 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_462 | PASS | - | funds ad_11 scope_939 $62; $63 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_463 | PASS | - | funds ad_92 scope_940 $62, ad_93 scope_941 $35; $28 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_464 | PASS | - | funds ad_11 scope_943 $125; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_465 | PASS | - | funds ad_37 scope_1431 $57, ad_38 scope_1432 $88; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_466 | PASS | - | funds ad_11 scope_562 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_467 | PASS | - | funds ad_13 scope_945 $130; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_468 | PASS | - | funds ad_123 scope_947 $155; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_469 | PASS | - | funds ad_37 scope_1309 $155; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_470 | PASS | - | funds nothing; $135 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_471 | PASS | - | funds ad_153 scope_152 $150; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_472 | PASS | - | funds ad_51 scope_949 $62, ad_51 scope_950 $35; $28 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_473 | PASS | - | funds ad_38 scope_952 $77; $78 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_474 | PASS | - | funds ad_182 scope_231 $155; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_477 | PASS | - | funds ad_12 scope_568 $116; $14 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, spec_retry 1, planner 1; plan draft |
| case_479 | PASS | - | funds ad_181 scope_227 $150; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_480 | PASS | - | funds ad_58 scope_955 $135; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_481 | PASS | - | funds ad_107 scope_572 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_482 | PASS | - | funds ad_101 scope_574 $67; $68 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_483 | PASS | - | funds ad_67 scope_1312 $145; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_484 | PASS | - | funds ad_63 scope_957 $140; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_485 | PASS | - | funds ad_46 scope_1315 $120; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_486 | PASS | - | funds ad_165 scope_183 $140; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_487 | PASS | - | funds ad_05 scope_576 $60; $60 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_488 | PASS | - | funds ad_75 scope_961 $155; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_490 | PASS | - | funds ad_75 scope_317 $85, ad_76 scope_318 $78; $41 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1, repair 1; plan repaired; guards raised G14 |
| case_491 | PASS | - | funds ad_132 scope_964 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_492 | PASS | - | funds ad_124 scope_967 $77; $78 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_494 | PASS | - | funds ad_09 scope_1318 $125; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 3, planner 1; plan draft |
| case_495 | PASS | - | funds ad_131 scope_1433 $70, ad_132 scope_1434 $50; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_497 | PASS | - | funds ad_113 scope_581 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_498 | PASS | - | funds ad_68 scope_583 $72; $73 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_499 | PASS | - | funds ad_41 scope_970 $160; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_500 | PASS | - | funds ad_139 scope_1435 $75, ad_140 scope_1436 $55; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_501 | PASS | - | funds ad_164 scope_181 $140; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_502 | PASS | - | funds ad_01 scope_1321 $120; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_503 | PASS | - | funds ad_186 scope_246 $125; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_505 | PASS | - | funds ad_117 scope_975 $75, ad_118 scope_976 $35; $40 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_507 | PASS | - | funds ad_37 scope_586 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_510 | PASS | - | funds ad_132 scope_590 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_512 | PASS | - | funds ad_11 scope_980 $62, ad_11 scope_981 $35; $28 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_513 | PASS | - | funds nothing; $135 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 1, media_describe 2, planner 1; plan draft |
| case_514 | PASS | - | funds ad_93 scope_983 $62; $63 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_515 | WARN | L3_grounding | creative_recommendations_json.reference: 431401 is in no record, request or figure of the row. Plan: funds ad_72 scope_1437 $85, ad_71 scope_1438 $65; $0 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_516 | PASS | - | funds ad_11 scope_1325 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_517 | PASS | - | funds ad_33 scope_1328 $150; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_518 | PASS | - | funds ad_127 scope_594 $160; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_519 | PASS | - | funds ad_24 scope_984 $140; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_520 | PASS | - | funds ad_13 scope_596 $123; $7 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_521 | PASS | - | funds ad_75 scope_598 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_522 | PASS | - | funds ad_93 scope_600 $62; $63 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_523 | PASS | - | funds ad_85 scope_1439 $70, ad_86 scope_1440 $35; $15 unallocated; 1 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_525 | PASS | - | funds ad_108 scope_601 $70; $70 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_526 | PASS | - | funds ad_97 scope_990 $65, ad_98 scope_991 $35; $30 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_528 | PASS | - | funds ad_174 scope_211 $130; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_529 | PASS | - | funds ad_93 scope_994 $62, ad_93 scope_995 $35; $28 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_531 | PASS | - | funds ad_177 scope_219 $140; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_532 | PASS | - | funds ad_11 scope_1441 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_533 | PASS | - | funds ad_41 scope_1442 $60, ad_42 scope_1443 $90; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_534 | PASS | - | funds ad_131 scope_1331 $120; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_535 | PASS | - | funds ad_63 scope_605 $140; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_536 | PASS | - | funds ad_204 scope_1333 $140; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_537 | PASS | - | funds ad_55 scope_996 $65, ad_55 scope_997 $35; $30 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_538 | PASS | - | funds ad_23 scope_999 $135; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_539 | PASS | - | funds ad_143 scope_127 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_541 | PASS | - | funds ad_139 scope_250 $130; $0 unallocated; 2 comparison(s) | 4 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_542 | PASS | - | funds ad_108 scope_606 $140; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_543 | PASS | - | funds ad_85 scope_1003 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_544 | PASS | - | funds ad_117 scope_1006 $150; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_545 | PASS | - | funds ad_98 scope_608 $65; $65 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_546 | PASS | - | funds ad_29 scope_1008 $72, ad_29 scope_1009 $35; $38 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_547 | PASS | - | funds ad_124 scope_1011 $155; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_548 | PASS | - | funds ad_113 scope_609 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_550 | PASS | - | funds ad_145 scope_131 $125; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_551 | PASS | - | funds ad_136 scope_613 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_552 | PASS | - | funds ad_63 scope_1013 $70, ad_64 scope_1014 $35; $35 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_553 | PASS | - | funds ad_139 scope_615 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_554 | PASS | - | funds ad_114 scope_617 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_555 | PASS | - | funds ad_64 scope_619 $70; $70 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_556 | PASS | - | funds ad_28 scope_1015 $72, ad_29 scope_1016 $35; $38 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised NOFIT |
| case_557 | PASS | - | funds ad_51 scope_1018 $62; $63 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_559 | PASS | - | funds ad_51 scope_622 $62; $63 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_561 | PASS | - | funds ad_67 scope_187 $145; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_562 | PASS | - | funds ad_54 scope_623 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_565 | PASS | - | funds ad_184 scope_239 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_567 | PASS | - | funds ad_37 scope_1025 $155; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_568 | PASS | - | funds ad_09 scope_627 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_569 | PASS | - | funds ad_51 scope_1444 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_570 | PASS | - | funds ad_12 scope_1335 $130; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 1, planner 1; plan draft |
| case_571 | PASS | - | funds ad_23 scope_628 $67; $68 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_572 | PASS | - | funds ad_131 scope_1337 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_573 | WARN | L3_grounding | rationale: delivery_2321 is named but not cited in evidence_refs. Plan: funds ad_113 scope_1340 $145; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_574 | PASS | - | funds ad_33 scope_1027 $150; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_575 | PASS | - | funds ad_34 scope_1029 $75, ad_34 scope_1030 $35; $40 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_576 | PASS | - | funds ad_61 scope_1032 $67; $68 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_577 | PASS | - | funds ad_51 scope_630 $125; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_578 | PASS | - | funds ad_108 scope_632 $70; $70 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1, repair 1; plan repaired; guards raised MISSING |
| case_579 | PASS | - | funds ad_210 scope_1342 $140; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_580 | PASS | - | funds ad_82 scope_634 $160; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_581 | PASS | - | funds ad_67 scope_1344 $145; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_582 | PASS | - | funds ad_72 scope_1347 $150; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_584 | PASS | - | funds ad_42 scope_1033 $80, ad_42 scope_1034 $35; $45 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_585 | PASS | - | funds ad_118 scope_1035 $75, ad_118 scope_1036 $35; $40 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_586 | PASS | - | funds ad_75 scope_638 $139; $16 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_587 | PASS | - | funds ad_58 scope_1351 $135; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_588 | PASS | - | funds ad_218 scope_1353 $125; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_589 | PASS | - | funds ad_50 scope_1037 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_590 | PASS | - | funds ad_131 scope_640 $120; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_591 | PASS | - | funds ad_124 scope_1039 $77, ad_124 scope_1040 $35; $43 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_592 | PASS | - | funds ad_75 scope_315 $69, ad_76 scope_316 $78; $57 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_593 | PASS | - | funds ad_139 scope_1041 $130; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_595 | WARN | L3_grounding | creative_recommendations_json.reference: 29 is in no record, request or figure of the row (+2 more). Plan: funds ad_71 scope_1355 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_596 | PASS | - | funds ad_41 scope_162 $160; $0 unallocated; 2 comparison(s) | 4 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_597 | PASS | - | funds ad_11 scope_642 $62; $63 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_598 | PASS | - | funds ad_33 scope_303 $60, ad_34 scope_304 $82; $65 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_599 | PASS | - | funds ad_58 scope_1358 $135; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_600 | PASS | - | funds ad_63 scope_1445 $50, ad_64 scope_1446 $80; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_601 | PASS | - | funds ad_13 scope_1361 $130; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_602 | PASS | - | funds ad_131 scope_1047 $120; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_603 | PASS | - | funds ad_67 scope_1050 $145; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_604 | PASS | - | funds ad_71 scope_644 $150; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_605 | PASS | - | funds ad_68 scope_1053 $72, ad_68 scope_1054 $35; $38 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_606 | PASS | - | funds ad_50 scope_1364 $125; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_607 | PASS | - | funds ad_37 scope_1367 $155; $0 unallocated; 0 comparison(s) | 4 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_608 | PASS | - | funds ad_29 scope_1056 $145; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_609 | PASS | - | funds ad_140 scope_646 $65; $65 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_610 | PASS | - | funds ad_123 scope_1369 $155; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_611 | PASS | - | funds ad_135 scope_1058 $125; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_612 | PASS | - | funds ad_197 scope_1371 $145; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_613 | PASS | - | funds ad_180 scope_225 $145; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_614 | PASS | - | funds ad_21 scope_1373 $116; $19 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_617 | PASS | - | funds ad_92 scope_1066 $125; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_618 | PASS | - | funds ad_41 scope_1447 $95, ad_42 scope_1448 $65; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_describe 2, planner 1; plan draft |
| case_619 | PASS | - | funds ad_82 scope_647 $80; $80 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_620 | PASS | - | funds ad_64 scope_1068 $70, ad_64 scope_1069 $35; $35 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_621 | PASS | - | funds ad_85 scope_648 $120; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_622 | PASS | - | funds ad_97 scope_1070 $130; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_624 | PASS | - | funds ad_117 scope_1074 $150; $0 unallocated; 0 comparison(s) | 6 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_625 | PASS | - | funds ad_76 scope_1375 $128; $27 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_626 | PASS | - | funds ad_81 scope_649 $160; $0 unallocated; 0 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_627 | PASS | - | funds ad_203 scope_1377 $130; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_check 2, media_describe 2, planner 1; plan draft |
| case_628 | PASS | - | funds ad_81 scope_1449 $60, ad_82 scope_1450 $90; $10 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_629 | PASS | - | funds ad_76 scope_1078 $77; $78 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_631 | PASS | - | funds ad_97 scope_1451 $80, ad_98 scope_1452 $50; $0 unallocated; 1 comparison(s) | 3 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_632 | PASS | - | funds ad_168 scope_194 $155; $0 unallocated; 2 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_634 | PASS | - | funds ad_37 scope_653 $155; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_635 | PASS | - | funds ad_139 scope_654 $130; $0 unallocated; 0 comparison(s) | 2 placements and 0 test arms computed; calls: spec 1, planner 1; plan draft |
| case_638 | WARN | L3_grounding | creative_recommendations_json.reference: 29 is in no record, request or figure of the row (+2 more). Plan: funds ad_188 scope_1453 $150; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_639 | PASS | - | funds nothing; $150 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, media_describe 1, planner 1; plan draft |
| case_640 | PASS | - | funds ad_189 scope_1458 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_641 | PASS | - | funds ad_190 scope_1460 $120; $0 unallocated; 1 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_642 | PASS | - | funds ad_107 scope_1462 $140; $0 unallocated; 0 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1; plan draft |
| case_643 | PASS | - | funds nothing; $140 unallocated; 0 comparison(s) | 3 placements and 2 test arms computed; calls: spec 1, planner 1, repair 1; plan repaired; guards raised G14 |
