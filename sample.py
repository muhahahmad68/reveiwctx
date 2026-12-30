import csv, random, sys
src, n = sys.argv[1], int(sys.argv[2])
rows = list(csv.reader(open(src)))
head, body = rows[0], rows[1:]
random.seed(1)
out = "labeled_" + src.replace("labels_", "")
csv.writer(open(out, "w", newline="")).writerows([head] + random.sample(body, min(n, len(body))))
print("wrote", out)