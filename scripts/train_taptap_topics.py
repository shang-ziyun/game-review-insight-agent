"""Train one binary topic classifier per platform topic on weak keyword labels."""
import json
import math
import random
from app.platform_topics import LOCAL, MODEL, SEEDS, features, labels

def main():
    rows = json.loads((LOCAL / "reviews.json").read_text(encoding="utf8"))
    unique = sorted({r["text"].strip() for r in rows})
    rng = random.Random(42)
    rng.shuffle(unique)
    samples = [(features(text), set(labels(text))) for text in unique]
    cut = int(len(samples)*0.8)
    train, test = samples[:cut], samples[cut:]
    model = {}
    print("unique/train/test", len(samples), len(train), len(test))
    for name in SEEDS:
        positives = sum(name in y for _, y in train)
        if not 0 < positives < len(train):
            continue
        weights = {}
        bias = math.log(positives / (len(train)-positives))
        for epoch in range(24):
            rng.shuffle(train)
            for x, y in train:
                score = bias + sum(weights.get(k, 0) for k in x)
                prob = 1 / (1 + math.exp(-max(-30, min(30, score))))
                error = 0.12 * ((name in y) - prob) / (1 + epoch*0.08)
                bias += error
                for k in x:
                    weights[k] = weights.get(k, 0) + error
        model[name] = (bias, weights)
        pred = [bias+sum(weights.get(k,0) for k in x)>=0 for x,_ in test]
        tp=sum(p and name in y for p,(_,y) in zip(pred,test))
        print(name, "train_positive",positives,"holdout_TP/predicted/weak_positive",tp,sum(pred),sum(name in y for _,y in test))
    MODEL.write_text(json.dumps(model,ensure_ascii=False),encoding="utf8")

if __name__ == "__main__":
    main()

