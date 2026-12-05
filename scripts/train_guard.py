"""Train the ML guard (TF-IDF word+char n-grams + logistic regression). Offline, no API key."""
import json, joblib
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import make_pipeline, make_union
from sklearn.linear_model import LogisticRegression
r = Path(__file__).resolve().parents[1]
d = json.load(open(r / "data/guard/train.json"))
X = d["attack"] + d["benign"]; y = [1] * len(d["attack"]) + [0] * len(d["benign"])
m = make_pipeline(make_union(TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True), TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)),
                  LogisticRegression(C=10, class_weight="balanced", max_iter=2000))
m.fit(X, y); joblib.dump(m, r / "data/guard/guard.joblib"); print("trained", len(X))
