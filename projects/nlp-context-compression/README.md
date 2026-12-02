# Less Context, Better Answers?

Evaluating Query-Aware Context Compression for Small Language Models. CISC7021 Applied Natural Language Processing, Group 50.

## Research question and method

Can a small language model maintain answer quality while receiving less supporting text? The group ranked passages, sentences, and neighboring-sentence windows with BM25, then tested evidence budgets of 256, 512, and 1,024 tokens. The results shown here are from Qwen2.5-3B-Instruct on the same 300 held-out questions. The larger study also compared matched runs with Qwen2.5-1.5B-Instruct.

## Dataset and sharing scope

The source manifest identifies the [Lost in the Middle QA benchmark](https://github.com/nelson-liu/lost-in-the-middle/tree/main/qa_data/10_total_documents), based on Natural Questions, with ten candidate passages per question. The group used 100 development questions and 300 held-out questions. Dataset redistribution permission has not been confirmed. This showcase contains only aggregate metrics and figures, not benchmark records, predictions, model weights, original notebooks, or the group report.

## Results

| Qwen2.5-3B condition | Mean evidence tokens | Exact match | Token F1 |
|---|---:|---:|---:|
| Full context | 1,424.82 | 40.67% | 49.39% |
| BM25 passages, 256-token budget | 187.54 | 32.33% | 38.50% |
| BM25 passages, 1,024-token budget | 960.27 | 37.33% | 45.70% |

At the 256-token budget, passage selection reduced average evidence length by 86.84%, but lowered both answer-quality scores. The experiment does not establish equivalence with the full-context baseline at 1,024 tokens. The results come from one benchmark, one prompt, and one model family.

![Answer quality versus mean evidence tokens](images/quality_vs_evidence.png)

![Exact match and token F1 by selection method and evidence budget](images/heldout_answer_quality.png)

## What can be checked here

Open [the aggregate results CSV](heldout_condition_summary.csv) and filter `method` for `full_context` and `bm25_passage`, with passage budgets `256` and `1024`. `evidence_tokens` is the mean amount of text supplied. Multiply `EM`, `F1`, and `evidence_reduction_vs_full` by 100 to compare with the displayed percentages.

This is a results showcase, not a standalone reproduction package. The original group notebooks used Google Colab and Google Drive. This local entry does not supply the runnable notebooks or their dependencies, and no fresh GPU run was performed.
