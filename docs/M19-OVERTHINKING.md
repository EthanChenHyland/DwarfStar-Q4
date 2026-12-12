# M19: 0.4.0 the default model stops overthinking: a mixed-precision target

M18 found that the default model, the uniform MLX 4-bit conversion, spent two to three times the GGUF models' tokens on
the same agent task. M19 finds why and replaces the target. Model, tokenizer, chat template, draft, Splash, profiles,
port, served name, context and sampling are unchanged.

## Cause

Ruled out first: the requests (wire receipts identical but for the model name), the chat template (M9's IQ3_XXS
candidate rendered the same template and was brief) and training (that candidate was the unmodified base model too).

What differs is precision. The uniform conversion stores every projection at 4 bits. The GGUFs keep the small dense path
(attention, Gated DeltaNet, shared expert, hyper-connections, sparse-attention indexer) at 8 bits or BF16. Measured
against the GGUF's 8-bit copies of the same official tensors, the uniform conversion's dense path is 9-15% off (relative
RMS, median 11%). M1 had recorded this as an unmeasured risk of the format.

**Test.** A scratch copy of the old target with only the dense path at 8 bits (472 modules, 0.7% error, values taken
from the unmodified tensors of the local GGUF, 0.8 GB more), everything else untouched. One captured agent request
(the ledger task's deliberation, 15,255 tokens, LOW) was replayed byte for byte with seeds 1-12:

| Target | Median output tokens | Range | First action is an edit |
|---|---|---|---|
| Uniform 4-bit (0.1.0-0.3.0) | 4,737 | 3,008-24,644 | 1 of 12 |
| The same, dense path at 8 bits | 2,920 | 2,358-5,769 | 8 of 12 |
| Abliterated GGUF | 3,015 | 2,475-3,945 | 10 of 12 |
| **oQ4e (0.4.0)** | 2,495 | 1,538-3,067 | 11 of 12 |

24,644 is the reasoning limit: a runaway. A second captured request, an easy one, showed no difference between the first
three. In full agent runs the scratch copy used 79K tokens where the old target used 134K and oQ4e 50K, so the dense path
is a large part of the cause, not all of it. The rest was not isolated; oQ4e also rounds its 4-bit experts with an
importance matrix and holds the output head at 6 bits and the embeddings at 8.

## Change

* Target: `mlx-community/Qwen4-35B-A3B-oQ4e-mtp` @ `b2ba2a33a33b9885ec2795ad418bcf54735499d1`, Apache-2.0 by its card, from
  the publisher of the earlier one: 4-bit experts, 8-bit dense path. Stock Splash 1.7.7-m1 reads its layout (split
  hyper-connection and n-gram modules) and ignores its MTP head. 332 of its 333 vision tensors are byte-identical to the
  earlier target's.
* It ships no `tokenizer.json` or chat template, only Python that Splash never runs. The tokenizer, template and image
  processor files are pinned from the earlier target, so prompts are token-identical; its Python files are not fetched.
* `acquire`: a file entry may name its own `repository` and full `revision` (`file_source`); small Hub files that another
  completed directory records by git blob are cloned like the SHA-256 ones. The catalog refuses half a pin.

## Results (2026-12-12, M1 Max 64 GiB, Splash 1.7.7-m1, one request at a time)

| Agent work, same harness | Uniform 4-bit | oQ4e |
|---|---|---|
| Nine LOW runs (inventory, ledger, bookings; three each) | 133,928 tokens, 2,165 s | 50,454 tokens, 870 s |
| Longest single turn in them | 23,070 tokens | 8,667 tokens |
| Every hidden check passed | 9 of 9 | 8 of 9 |
| The bookings task, ten more LOW runs | 10 of 10; 184,437 tokens, 2,776 s | 10 of 10; 54,417 tokens, 951 s |
| Repetition-guard stops | 1 | 0 |
| Ledger, LOW/HIGH/XHIGH, three runs each (old: M18) | 9 fixed, median 11,858 tokens, 190 s | 9 fixed, median 4,752 tokens, 82 s |

The miss: one bookings run fixed both bugs, but its new `free_slots` returned a slot past the window when a booking
started after it. Its own tests did not cover that.

| Accuracy | Uniform 4-bit | oQ4e |
|---|---|---|
| M18's ten problems, greedy, three efforts | 30 of 30 | 28 of 30 (one problem, off by one, at HIGH and XHIGH) |
| The same at the product's sampling, LOW and HIGH, eight seeds | 158 of 160 | 156 of 160 |
| Sixteen step-counting and tracing problems, HIGH, three seeds | 47 of 48 | 48 of 48 |

| Other checks on oQ4e | |
|---|---|
| Profiles, tool round trips, vision | 20 of 20, 5 of 5, 8 of 8 |
| Prefill at 8K, 32K, 128K | 669, 591, 523 tok/s (earlier target in M6: 687, 602, 528); needles and follow-ups correct |
| Decode | 118-120 tok/s on the ten problems (earlier 128-134); about the same in agent work (79 against 78) |
| Memory | Splash plans 24.9 GiB at 128K; 22.7 GiB at ready; 39.1 GiB after some 30 agent sessions and two 128K prompts |
| Guarded agent with receipts; image through the agent; Workstation image chat resumed after a service restart | all passed |

## Limits

* Small samples on this Mac's own tasks; accuracy is level within them, not proven equal.
* Not re-run on these weights: contexts beyond 128K (M6's ladder to 1M used the earlier target) and an image pasted into
  Zed itself (M4). Zed runs the agent path tested here.
* The Mac slept (lid closed) during one replay and one model start; no time from either is reported. No timed agent run
  above was interrupted.

Evidence: `~/AI/DwarfStar-Q4/Manifests/evidence/m19/`.
