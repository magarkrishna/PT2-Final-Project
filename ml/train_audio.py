import argparse
import json
from collections import Counter
from pathlib import Path

import joblib
import librosa
import matplotlib
import numpy as np
import torch
from matplotlib import pyplot as plt
from sklearn.base import clone
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from transformers import AutoFeatureExtractor, AutoModel

MODEL_ID = "facebook/wav2vec2-base"
CLASSES = ["angry", "disgust", "fearful", "happy", "neutral", "sad", "surprised"]
WEIGHTS = {
    "angry": 0.6,
    "disgust": 0.2,
    "fearful": 0.3,
    "happy": 1.0,
    "neutral": 0.5,
    "sad": 0.1,
    "surprised": 0.9,
}
# RAVDESS filename emotion codes; calm (02) merged into neutral.
EMOTION_BY_CODE = {
    1: "neutral",
    2: "neutral",
    3: "happy",
    4: "sad",
    5: "angry",
    6: "fearful",
    7: "disgust",
    8: "surprised",
}
SPLIT_ACTORS = {
    "train": list(range(1, 17)),
    "validation": list(range(17, 21)),
    "test": list(range(21, 25)),
}


def parse_clip(path: Path) -> tuple[str, int]:
    parts = path.stem.split("-")
    if len(parts) != 7:
        raise ValueError(f"Unexpected RAVDESS filename: {path.name}")
    emotion_code = int(parts[2])
    actor = int(parts[6])
    return EMOTION_BY_CODE[emotion_code], actor


def metrics_for(y_true, y_pred) -> dict:
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "uar": float(balanced_accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ravdess", default="data/ravdess")
    parser.add_argument("--out", default="trained")
    parser.add_argument("--results", default="results")
    parser.add_argument("--model-id", default=MODEL_ID)
    parser.add_argument("--cache-dir", default="cache/huggingface")
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()

    ravdess = Path(args.ravdess)
    out_dir = Path(args.out)
    results_dir = Path(args.results)
    out_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)

    files = sorted(ravdess.rglob("*.wav"))
    if not files:
        raise SystemExit(f"No .wav files found under {ravdess}")
    print(f"Found {len(files)} clips")

    feature_extractor = AutoFeatureExtractor.from_pretrained(
        args.model_id, cache_dir=args.cache_dir
    )
    model = AutoModel.from_pretrained(args.model_id, cache_dir=args.cache_dir).eval()

    labels: list[str] = []
    actors: list[int] = []
    embeddings: list[np.ndarray] = []
    mfcc_features: list[np.ndarray] = []

    for start in range(0, len(files), args.batch_size):
        batch_files = files[start:start + args.batch_size]
        waveforms = []
        for path in batch_files:
            label, actor = parse_clip(path)
            labels.append(label)
            actors.append(actor)
            y, _sr = librosa.load(str(path), sr=16000, mono=True)
            waveforms.append(y)
            mfcc = librosa.feature.mfcc(y=y, sr=16000, n_mfcc=20)
            mfcc_features.append(np.concatenate([mfcc.mean(axis=1), mfcc.std(axis=1)]))

        inputs = feature_extractor(
            waveforms, sampling_rate=16000, return_tensors="pt", padding=True
        )
        lengths = model._get_feat_extract_output_lengths(
            torch.tensor([len(w) for w in waveforms])
        )
        with torch.no_grad():
            hidden = model(**inputs).last_hidden_state
        for i, length in enumerate(lengths):
            embeddings.append(hidden[i, : int(length)].mean(dim=0).cpu().numpy())

        done = start + len(batch_files)
        if done % 256 < args.batch_size or done == len(files):
            print(f"  embedded {done}/{len(files)}")

    X_emb = np.stack(embeddings).astype(np.float32)
    X_mfcc = np.stack(mfcc_features).astype(np.float32)
    y_all = np.array(labels)
    actor_arr = np.array(actors)
    masks = {
        name: np.isin(actor_arr, actor_ids) for name, actor_ids in SPLIT_ACTORS.items()
    }
    print("counts:", {name: int(mask.sum()) for name, mask in masks.items()})

    def subset(X, split_name):
        return X[masks[split_name]], y_all[masks[split_name]]

    # MFCC baseline (same split, same head family).
    baseline = make_pipeline(
        StandardScaler(),
        LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000),
    )
    X_mfcc_train, y_train = subset(X_mfcc, "train")
    X_mfcc_val, y_val = subset(X_mfcc, "validation")
    X_mfcc_test, y_test = subset(X_mfcc, "test")
    baseline.fit(X_mfcc_train, y_train)
    baseline_metrics = {
        "validation": metrics_for(y_val, baseline.predict(X_mfcc_val)),
        "test": metrics_for(y_test, baseline.predict(X_mfcc_test)),
    }
    print("MFCC baseline:", baseline_metrics)

    X_train, _ = subset(X_emb, "train")
    X_val, _ = subset(X_emb, "validation")
    X_test, _ = subset(X_emb, "test")

    candidates = {
        "logreg_c0.1": make_pipeline(
            StandardScaler(),
            LogisticRegression(C=0.1, class_weight="balanced", max_iter=1000),
        ),
        "logreg_c1": make_pipeline(
            StandardScaler(),
            LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000),
        ),
        "logreg_c10": make_pipeline(
            StandardScaler(),
            LogisticRegression(C=10.0, class_weight="balanced", max_iter=1000),
        ),
        "mlp128": make_pipeline(
            StandardScaler(),
            MLPClassifier(hidden_layer_sizes=(128,), max_iter=300, random_state=42),
        ),
    }

    candidate_results = []
    fitted = {}
    for name, candidate in candidates.items():
        pipe = clone(candidate)
        pipe.fit(X_train, y_train)
        val_metrics = metrics_for(y_val, pipe.predict(X_val))
        fitted[name] = pipe
        candidate_results.append({"name": name, "validation": val_metrics})
        print(f"candidate {name}: val macro_F1={val_metrics['macro_f1']:.4f}")

    best_name = max(candidate_results, key=lambda r: r["validation"]["macro_f1"])["name"]
    best_model = fitted[best_name]
    y_pred = best_model.predict(X_test)
    test_metrics = metrics_for(y_test, y_pred)
    report = classification_report(
        y_test, y_pred, labels=CLASSES, output_dict=True, zero_division=0
    )
    cm = confusion_matrix(y_test, y_pred, labels=CLASSES)
    print(f"selected {best_name}: test={test_metrics}")

    artifact_path = out_dir / "audio_classifier.joblib"
    joblib.dump(
        {
            "model": best_model,
            "classes": CLASSES,
            "weights": WEIGHTS,
            "embedding_model": args.model_id,
            "classifier": best_name,
        },
        artifact_path,
    )

    metadata = {
        "embedding_model": args.model_id,
        "classifier": best_name,
        "classes": CLASSES,
        "weights": WEIGHTS,
        "chunk_seconds": 3,
        "pooling": "mean over wav2vec2 last_hidden_state frames",
        "label_mapping": {
            "01_neutral": "neutral",
            "02_calm": "neutral (merged)",
            "03_happy": "happy",
            "04_sad": "sad",
            "05_angry": "angry",
            "06_fearful": "fearful",
            "07_disgust": "disgust",
            "08_surprised": "surprised",
        },
        "split_actors": SPLIT_ACTORS,
        "test_metrics": test_metrics,
    }
    (out_dir / "model_metadata.json").write_text(json.dumps(metadata, indent=2))

    metrics = {
        "dataset": {
            "name": "RAVDESS speech clips (Audio_Speech_Actors_01-24.zip)",
            "source": "Zenodo record 1188976",
            "n_clips": int(len(files)),
            "calm_merged_into_neutral": True,
        },
        "split": {
            name: {
                "actors": actor_ids,
                "n_clips": int(masks[name].sum()),
                "class_counts": {
                    cls: int(c) for cls, c in Counter(y_all[masks[name]]).items()
                },
            }
            for name, actor_ids in SPLIT_ACTORS.items()
        },
        "embedding_model": args.model_id,
        "embedding_dim": int(X_emb.shape[1]),
        "baseline_mfcc_logreg": baseline_metrics,
        "candidates": candidate_results,
        "selected": {
            "name": best_name,
            "test": test_metrics,
            "classification_report": {
                cls: {k: float(report[cls][k]) for k in ["precision", "recall", "f1-score"]}
                | {"support": int(report[cls]["support"])}
                for cls in CLASSES
            },
        },
    }
    (results_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))

    fig, ax = plt.subplots(figsize=(8, 7))
    image = ax.imshow(cm, cmap="Blues")
    fig.colorbar(image, ax=ax)
    ax.set_xticks(range(len(CLASSES)), CLASSES, rotation=45, ha="left")
    ax.set_yticks(range(len(CLASSES)), CLASSES)
    ax.set_xlabel("Predicted label")
    ax.set_ylabel("True label")
    ax.set_title(f"Confusion matrix ({best_name}, test actors 21-24)")
    for i in range(len(CLASSES)):
        for j in range(len(CLASSES)):
            ax.text(j, i, str(cm[i, j]), ha="center", va="center")
    fig.tight_layout()
    fig.savefig(results_dir / "confusion_matrix.png", dpi=150)
    plt.close(fig)

    print(f"Wrote {artifact_path}, {out_dir / 'model_metadata.json'}")
    print(f"Wrote {results_dir / 'metrics.json'}, {results_dir / 'confusion_matrix.png'}")


if __name__ == "__main__":
    main()








