# YOLO-seg run record

Status: implemented

`AC-DET-01` through `AC-DET-21` are already spent on learned detection.
This document continues at `AC-DET-22`.

## Intent

The run record published beside a YOLO-seg checkpoint should describe the
training Ultralytics actually did. A single placeholder epoch, a zero loss,
and the classifier's image side hide a finished run. An export directory
that keeps images from an earlier export trains on frames the current call
did not name.

## Scope

**In scope:**

- One run-record epoch per data row of Ultralytics `results.csv`.
- Train loss as the sum of the box, segmentation, classification, and
  distribution-focal losses on that row.
- Epoch duration from the cumulative `time` column when Ultralytics wrote
  one.
- Selection on mask mAP 50-95, keeping the best epoch when a later score is
  strictly greater.
- The image side Ultralytics trained at.
- A visible error when `results.csv` is missing or cannot be read.
- `clave yolo-run-record`, which rewrites an existing run record from a
  finished Ultralytics directory and does not train.
- Deleting, before a new export, only the image files, label files, and
  `data.yaml` the exporter writes.
- Leaving `training.batch_size` and `training.learning_rate` on the
  configuration digest, and out of the Ultralytics call.

**Out of scope:**

- Passing `batch_size` or `learning_rate` into Ultralytics.
- Changing checkpoint bytes, or the pin in
  `configs/checkpoints/yolo8n-seg.yml`.
- Retraining `yolo8n-seg`.
- Deleting files in the export root that this exporter does not write.
- Recomputing mean intersection over union. `clave validate` remains the
  published perception score.

## Acceptance criteria

`AC-DET-22`: When YOLO-seg training finishes and `results.csv` can be read,
the run record shall contain one epoch per data row. The epoch index shall
be the Ultralytics epoch minus one. Loss shall be the sum of
`train/box_loss`, `train/seg_loss`, `train/cls_loss`, and `train/dfl_loss`.
When a `time` column is present, `seconds` shall be the first row's time and
then the difference from the previous row. When `time` is absent, `seconds`
shall be 0. `selection_score` shall be `metrics/mAP50-95(M)`. `best_score`
and `best_epoch` shall name the greatest selection score, and an equal score
shall leave the earlier epoch in place. `selection_metric` shall be
`mask_map50_95`. `input_side_pixels` shall be the side passed to
Ultralytics, 640. The memory-budget side is not copied onto this record.

`AC-DET-23`: When `results.csv` is missing, empty, or lacks a required
column or a numeric cell, the system shall raise `YoloSegError` naming the
path. It shall not append an epoch whose loss is 0 and whose selection
score is empty.

`AC-DET-24`: When `clave yolo-run-record` is given an Ultralytics run
directory, or that directory's `results.csv`, and an existing run record,
the system shall replace the epoch list, the selection fields, and
`input_side_pixels` from `results.csv` and from `imgsz` in `args.yaml`. It
shall keep the record's candidate, seed, configuration digest, and dataset
digest. It shall not train, and it shall not modify a checkpoint.

`AC-DET-25`: When `export_dataset` writes a dataset, the system shall delete
`images/*.jpg`, `labels/*.txt`, and `data.yaml` under that root before
writing. Every other file under that root shall remain.

`AC-DET-26`: When YOLO-seg calls Ultralytics, the call shall omit
`training.batch_size` and `training.learning_rate`. The batch shall be the
minimum of the example count and 4, and at least 1. The optimizer argument
shall be omitted, so Ultralytics keeps its default optimizer and does not
apply `lr0`.

## Traceability

| ID | Test(s) |
|---|---|
| `AC-DET-22` | `test_ac_det_22_a_results_file_fills_one_epoch_per_row`, `test_ac_det_22_an_equal_score_keeps_the_earlier_epoch`, `test_ac_det_22_training_records_the_ultralytics_epochs` |
| `AC-DET-23` | `test_ac_det_23_a_missing_or_unreadable_results_file_is_an_error`, `test_ac_det_23_training_does_not_store_a_zero_loss_epoch` |
| `AC-DET-24` | `test_ac_det_24_an_existing_run_record_is_rebuilt_without_training` |
| `AC-DET-25` | `test_ac_det_25_export_drops_stale_pairs_and_keeps_other_files` |
| `AC-DET-26` | `test_ac_det_26_ultralytics_does_not_receive_batch_size_or_learning_rate` |

## Constraints

- Epoch indexes in the run record start at 0, matching the other trainers.
  Ultralytics numbers the first epoch 1.
- The batch cap of 4 and the image side of 640 are the values this path
  passes. They are not the `batch_size` and `learning_rate` keys in
  `configs/training/yolo8n_seg.yml`.
- Rebuilding a record requires that record to exist. The command does not
  invent a dataset digest.
- `time` in `results.csv` is seconds since training started. A later row
  with a smaller time is an unreadable file.

## Design notes

Train loss is the sum of the four training losses Ultralytics logs for a
segmentation model. Mask mAP 50-95 is the selection score because it is the
mask metric in `results.csv`. Mean intersection over union on the validation
corpus stays the score `clave validate` publishes.

The image side written during training is the `imgsz` argument of that
call. A rebuild reads `imgsz` from the `args.yaml` beside `results.csv`, so
a finished run keeps the side it trained at.

The exporter owns `images/*.jpg`, `labels/*.txt`, and `data.yaml`. A note,
a PNG, or another directory in the same root stays. A symlink at `images/`
or `labels/` is refused, so the clear cannot follow a link out of the
export root.

From the repository root, this rewrites a finished run record and does not
train:

```bash
clave yolo-run-record \
  --results runs/.yolo8n-seg-runs/train \
  --record runs/yolo8n-seg.run.json
```

The command rewrites the run record only. Uploading it again uses the
existing checkpoint sync, which sends the `.pt` and the `.run.json` that
sit beside it.

## Open questions

No open question blocks this behavior. Passing the training file's batch
size and learning rate into Ultralytics would change the run that produced
the pinned checkpoint, so this document records the call as it is.
