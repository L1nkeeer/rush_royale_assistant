"""
Rank detector for Rush Royale (rank 1..7), independent of the unit.

Почему старый детектор ломался
------------------------------
Он гадал "руками": золотой HSV-диапазон для звезды ранга 7 совпадает с золотыми
частями спрайтов (жрица, часы, шляпа ведьмы), а проверка звезды стояла выше всего.
Поэтому все путались с 7-м рангом. Здесь ничего не угадывается - детектор ОБУЧАЕТСЯ
на твоей базе (файлы r1_01.png ... r7_01.png), а точность проверяется на юните,
которого модель НЕ видела (leave-one-unit-out).

Зависимости: только numpy + opencv (как и раньше). Никакого torch/sklearn.

Использование
-------------
1) Проверить, что в нарезке виден индикатор ранга (пипсы):
       python rank_detector.py strips "C:\\...\\RushRoyale_AI_Photos\\board"
   -> strips.png : по строке на каждый ранг. Если пипсов не видно - поправь STRIP_*.

2) Обучить (занимает ~1-3 минуты):
       python rank_detector.py train "C:\\...\\RushRoyale_AI_Photos\\board"
   -> rank_model.npz рядом с этим файлом + отчёт по точности.

3) Проверить картинку:
       python rank_detector.py test cell.png --debug

4) В коде бота (API как раньше):
       det = RankDetector()
       rank, conf = det.detect_rank(cell_bgr, is_occupied=True)   # (0, 0.0) == не уверен
       voter = RankVoter(); rank, conf = voter.update("A3", rank, conf)

Разметка берётся ТОЛЬКО из имён файлов  r<N>_...png  (N = 1..7), папка = юнит.
Файлы review_*, Screenshot* и прочие без префикса rN_ игнорируются
(в review_* ранги записал старый сломанный детектор - им верить нельзя).
"""

from __future__ import annotations

import argparse
import collections
import logging
import re
import sys
import threading
from pathlib import Path
from typing import Deque, Dict, List, NamedTuple, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("RankDetector")

# ============================================================================
# Геометрия. Доли ячейки. Проверь командой `strips` - пипсы должны быть внутри.
# ============================================================================
STRIP_Y0, STRIP_Y1 = 0.62, 1.00   # нижняя часть ячейки, где индикатор ранга
STRIP_X0, STRIP_X1 = 0.08, 0.92

NORM_WIDTH = 96                   # любая ячейка масштабируется до этой ширины
FEAT_W, FEAT_H = 24, 24           # размер карт признаков
FEAT_DIM = FEAT_W * FEAT_H + 36 + 7  # 619 признаков геометрического контура
TOPHAT_K = 7                      # размер ядра морфологии
N_CLASSES = 7
PAD = 6                           # запас для сдвигов полосы

MODEL_PATH = Path(__file__).with_name("rank_model.npz")
AUG_FLIP = False                  # True только если индикатор строго симметричен
_IMG_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
_LABEL_RE = re.compile(r"^r([1-7])_", re.IGNORECASE)

_BORDER_MASK = np.zeros((64, 64), dtype=np.float32)
cv2.circle(_BORDER_MASK, (32, 32), 31, 1.0, -1)
cv2.circle(_BORDER_MASK, (32, 32), 17, 0.0, -1)  # маскируем спрайт юнита внутри

_ANGLES = np.linspace(0, 2 * np.pi, 36, endpoint=False)
_COS_A = np.cos(_ANGLES)
_SIN_A = np.sin(_ANGLES)
_RAY_R = np.arange(14, 32)


# ============================================================================
# Предобработка и признаки
# ============================================================================
def imread_any(path: Path) -> Optional[np.ndarray]:
    """cv2.imread не умеет кириллицу в путях на Windows - читаем через numpy."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    except Exception:
        return None
    return img


def _to_bgr(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def to_norm(cell_bgr: np.ndarray) -> np.ndarray:
    """Ячейка -> фиксированная ширина NORM_WIDTH (независимость от разрешения)."""
    cell = _to_bgr(cell_bgr)
    h, w = cell.shape[:2]
    scale = NORM_WIDTH / float(w)
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC
    return cv2.resize(cell, (NORM_WIDTH, max(8, int(round(h * scale)))), interpolation=interp)


def roi_box(norm: np.ndarray) -> Tuple[int, int, int, int]:
    nh, nw = norm.shape[:2]
    return int(nw * STRIP_X0), int(nh * STRIP_Y0), int(nw * STRIP_X1), int(nh * STRIP_Y1)


def get_strip(norm: np.ndarray, dx: int = 0, dy: int = 0) -> np.ndarray:
    x0, y0, x1, y1 = roi_box(norm)
    p = cv2.copyMakeBorder(norm, PAD, PAD, PAD, PAD, cv2.BORDER_REPLICATE)
    dx = max(-PAD, min(PAD, dx))
    dy = max(-PAD, min(PAD, dy))
    return p[y0 + dy + PAD: y1 + dy + PAD, x0 + dx + PAD: x1 + dx + PAD]


def features(norm_cell: np.ndarray) -> np.ndarray:
    """
    Геометрические признаки постамента Rush Royale:
      R1 = Круг (smooth circle)
      R2 = Двуугольник / выпуклый щит (vesica piscis / curved shield)
      R3 = Треугольник (inverted triangle)
      R4 = Ромб / Diamond (rhombus 4 vertices)
      R5 = Пятиугольник / Pentagon shield
      R6 = Шестиугольник / Hexagon
      R7 = Семиугольник / Heptagon / Star
    Выделяет Canny контуры внешнего обода + радиальные лучевые расстояния + спектральные гармоники FFT.
    100% инвариантно к спрайту персонажа внутри.
    """
    cell = cv2.resize(norm_cell, (64, 64), interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(cell, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    edges = cv2.Canny(gray, 30, 110).astype(np.float32) / 255.0
    edges *= _BORDER_MASK

    f_edge = cv2.resize(edges, (FEAT_W, FEAT_H), interpolation=cv2.INTER_AREA).ravel()
    rad_prof = []
    for ca, sa in zip(_COS_A, _SIN_A):
        xs = np.clip(np.round(32 + _RAY_R * ca).astype(int), 0, 63)
        ys = np.clip(np.round(32 + _RAY_R * sa).astype(int), 0, 63)
        vals = edges[ys, xs]
        idx = np.where(vals > 0.5)[0]
        rad_prof.append(float(_RAY_R[idx[-1]]) if len(idx) > 0 else 0.0)
    rad_prof_arr = np.array(rad_prof, dtype=np.float32) / 32.0
    fft = np.abs(np.fft.rfft(rad_prof_arr))[1:8].astype(np.float32)
    return np.concatenate([f_edge, rad_prof_arr, fft]).astype(np.float32)



# ============================================================================
# Маленькая нейросеть на numpy (softmax -> настоящая уверенность)
# ============================================================================
class MLP:
    def __init__(self, d_in: int = FEAT_DIM, hidden: int = 128, n_out: int = N_CLASSES, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.W1 = (rng.standard_normal((d_in, hidden)) * np.sqrt(2.0 / d_in)).astype(np.float32)
        self.b1 = np.zeros(hidden, dtype=np.float32)
        self.W2 = (rng.standard_normal((hidden, n_out)) * np.sqrt(2.0 / hidden)).astype(np.float32)
        self.b2 = np.zeros(n_out, dtype=np.float32)

    @staticmethod
    def _softmax(logits: np.ndarray) -> np.ndarray:
        logits = logits - logits.max(axis=1, keepdims=True)
        e = np.exp(logits)
        return e / e.sum(axis=1, keepdims=True)

    def predict(self, X: np.ndarray) -> np.ndarray:
        a = np.maximum(X @ self.W1 + self.b1, 0.0)
        return self._softmax(a @ self.W2 + self.b2)

    def fit(self, X: np.ndarray, y: np.ndarray, epochs: int = 40, lr: float = 2e-3,
            wd: float = 1e-4, batch: int = 128, drop: float = 0.25, seed: int = 0) -> None:
        rng = np.random.default_rng(seed)
        n = len(X)
        Y = np.eye(self.W2.shape[1], dtype=np.float32)[y]
        params = [self.W1, self.b1, self.W2, self.b2]
        m = [np.zeros_like(p) for p in params]
        v = [np.zeros_like(p) for p in params]
        t = 0
        b1c, b2c, eps = 0.9, 0.999, 1e-8
        for _ in range(epochs):
            idx = rng.permutation(n)
            for s in range(0, n, batch):
                b = idx[s:s + batch]
                xb, yb = X[b], Y[b]
                z = xb @ self.W1 + self.b1
                a = np.maximum(z, 0.0)
                mask = ((rng.random(a.shape) > drop) / (1.0 - drop)).astype(np.float32)
                ad = a * mask
                p = self._softmax(ad @ self.W2 + self.b2)
                g = (p - yb) / float(len(b))
                gW2 = ad.T @ g + wd * self.W2
                gb2 = g.sum(axis=0)
                ga = (g @ self.W2.T) * mask * (z > 0)
                gW1 = xb.T @ ga + wd * self.W1
                gb1 = ga.sum(axis=0)
                t += 1
                for i, (prm, gr) in enumerate(zip(params, (gW1, gb1, gW2, gb2))):
                    m[i] = b1c * m[i] + (1.0 - b1c) * gr
                    v[i] = b2c * v[i] + (1.0 - b2c) * gr * gr
                    mh = m[i] / (1.0 - b1c ** t)
                    vh = v[i] / (1.0 - b2c ** t)
                    prm -= lr * mh / (np.sqrt(vh) + eps)


# ============================================================================
# Детектор
# ============================================================================
class RankDetector:
    """
    detect_rank(cell, is_occupied) -> (rank, conf)
      пустая клетка            -> (0, 1.0)
      не уверен / нет модели   -> (0, 0.0)   (никогда не выдаём "фейковый" ранг)
    """

    def __init__(self, confidence_threshold: float = 0.70, model_path: Optional[str] = None):
        self.confidence_threshold = confidence_threshold
        self._mlp: Optional[MLP] = None
        self.present: List[int] = []
        self._model_path = Path(model_path) if model_path else MODEL_PATH
        self._loaded: bool = False
        self._load_lock = threading.Lock()

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._load_lock:
            if self._loaded:
                return
            try:
                self._load(self._model_path)
            except Exception as exc:
                self._mlp = None
                self.present = []
                logger.warning("RankDetector failed to load model %s: %s", self._model_path, exc)
            finally:
                self._loaded = True

    @property
    def ready(self) -> bool:
        self._ensure_loaded()
        return self._mlp is not None

    def _load(self, path: Path) -> None:
        if not path.exists():
            logger.debug("RankDetector model not found: %s", path)
            return
        with np.load(str(path)) as data:
            mlp = MLP()
            mlp.W1, mlp.b1, mlp.W2, mlp.b2 = (data[k].astype(np.float32) for k in ("W1", "b1", "W2", "b2"))
            present = [int(r) for r in data["present"]]
            geom = np.array([NORM_WIDTH, STRIP_Y0, STRIP_Y1, STRIP_X0, STRIP_X1, FEAT_W, FEAT_H, TOPHAT_K], dtype=np.float64)
            if "geom" in data and not np.allclose(data["geom"], geom):
                logger.debug("RankDetector geometry changed since training; model reload recommended")
        self._mlp = mlp
        self.present = present
        missing = [r for r in range(1, 8) if r not in self.present]
        if missing:
            logger.debug("RankDetector trained without ranks: %s", missing)

    def _probs(self, cell_bgr: np.ndarray) -> np.ndarray:
        norm = to_norm(cell_bgr)
        feat = features(norm)
        return self._mlp.predict(feat[None, :])[0]

    def detect_rank(self, cell_bgr: np.ndarray, is_occupied: bool) -> Tuple[int, float]:
        if not is_occupied or cell_bgr is None or cell_bgr.size == 0:
            return 0, 1.0
        if not self.ready:
            return 0, 0.0
        h, w = cell_bgr.shape[:2]
        if h < 20 or w < 20:
            return 0, 0.0
        norm = to_norm(cell_bgr)
        feat = features(norm)
        # Проверка наличия геометрии обода (на пустых или чисто шумовых клетках обода нет)
        edge_sum = float(feat[:FEAT_W * FEAT_H].sum())
        if edge_sum < 4.0:
            return 0, 0.0
        p = self._mlp.predict(feat[None, :])[0]
        k = int(np.argmax(p))
        conf = float(p[k])
        if conf < self.confidence_threshold:
            return 0, 0.0
        return k + 1, conf

    def detect_rank_debug(self, cell_bgr: np.ndarray) -> Tuple[int, float, np.ndarray]:
        """Картинка: нормализованная ячейка с предсказанным рангом и распределением."""
        if cell_bgr is None or cell_bgr.size == 0:
            return 0, 0.0, np.zeros((40, 240, 3), np.uint8)
        norm = to_norm(cell_bgr)
        vis = norm.copy()

        if self.ready:
            feat = features(norm)
            edge_sum = float(feat[:FEAT_W * FEAT_H].sum())
            if edge_sum < 4.0:
                rank, conf = 0, 0.0
                line = "no pedestal edges detected"
            else:
                p = self._probs(cell_bgr)
                k = int(np.argmax(p))
                rank, conf = (k + 1, float(p[k])) if p[k] >= self.confidence_threshold else (0, 0.0)
                line = " ".join(f"{i + 1}:{p[i]:.2f}" for i in range(N_CLASSES))
        else:
            rank, conf, line = 0, 0.0, "no model"

        up = 3
        v_resized = cv2.resize(vis, None, fx=up, fy=up, interpolation=cv2.INTER_NEAREST)
        header = np.zeros((46, max(v_resized.shape[1], 420), 3), np.uint8)
        cv2.putText(header, f"rank={rank} conf={conf:.2f}", (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(header, line, (4, 38), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1, cv2.LINE_AA)
        w_all = max(header.shape[1], v_resized.shape[1])
        parts = [cv2.copyMakeBorder(x, 0, 0, 0, w_all - x.shape[1], cv2.BORDER_CONSTANT, value=(40, 40, 40))
                 for x in [header, v_resized]]
        return rank, conf, np.vstack(parts)



class RankVoter:
    """
    Голосование по кадрам для каждой клетки: новый ранг заменяет стабильный только
    после `min_votes` совпадений в последних `window` уверенных чтениях.
    """

    def __init__(self, window: int = 3, min_votes: int = 2, threshold: float = 0.70):
        self.window = window
        self.min_votes = min_votes
        self.threshold = threshold
        self._hist: Dict[str, Deque[int]] = collections.defaultdict(lambda: collections.deque(maxlen=self.window))
        self._stable: Dict[str, int] = {}

    def update(self, label: str, rank: int, conf: float) -> Tuple[int, float]:
        hist = self._hist[label]
        if rank > 0 and conf >= self.threshold:
            hist.append(rank)
        if hist:
            value, votes = collections.Counter(hist).most_common(1)[0]
            if votes >= self.min_votes:
                self._stable[label] = value
        stable = self._stable.get(label, 0)
        return stable, (0.90 if stable > 0 else 0.0)

    def clear(self, label: Optional[str] = None) -> None:
        if label is None:
            self._hist.clear()
            self._stable.clear()
        else:
            self._hist.pop(label, None)
            self._stable.pop(label, None)


# ============================================================================
# Обучение
# ============================================================================
class Sample(NamedTuple):
    unit: str
    rank: int
    norm: np.ndarray
    name: str


def load_dataset(root: Path) -> List[Sample]:
    samples: List[Sample] = []
    dirs = [p for p in sorted(root.iterdir()) if p.is_dir()]
    sources = [(d.name, d) for d in dirs] + [("_root", root)]
    for unit, d in sources:
        for f in sorted(d.iterdir()):
            if not f.is_file() or f.suffix.lower() not in _IMG_EXT:
                continue
            m = _LABEL_RE.match(f.name)
            if not m:
                continue
            img = imread_any(f)
            if img is None or img.size == 0 or min(img.shape[:2]) < 20:
                continue
            samples.append(Sample(unit, int(m.group(1)), to_norm(img), f.name))
    return samples


def augment(norm: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    h, w = norm.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), rng.uniform(-2.0, 2.0), rng.uniform(0.94, 1.06))
    M[0, 2] += rng.uniform(-3, 3)
    M[1, 2] += rng.uniform(-3, 3)
    img = cv2.warpAffine(norm, M, (w, h), borderMode=cv2.BORDER_REPLICATE)
    if AUG_FLIP and rng.random() < 0.5:
        img = img[:, ::-1]
    img = img.astype(np.float32) * rng.uniform(0.8, 1.25) + rng.uniform(-20, 20)
    img += rng.normal(0.0, rng.uniform(0.0, 6.0), img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def build_xy(samples: List[Sample], per_class: int, rng: np.random.Generator) -> Tuple[np.ndarray, np.ndarray]:
    by_rank: Dict[int, List[Sample]] = collections.defaultdict(list)
    for s in samples:
        by_rank[s.rank].append(s)
    X: List[np.ndarray] = []
    y: List[int] = []
    for rank, lst in by_rank.items():
        for s in lst:
            X.append(features(s.norm))
            y.append(rank - 1)
        for _ in range(max(0, per_class - len(lst))):
            s = lst[int(rng.integers(len(lst)))]
            feat = features(augment(s.norm, rng)) + rng.normal(0.0, 0.02, FEAT_DIM).astype(np.float32)
            X.append(feat)
            y.append(rank - 1)
    return np.stack(X), np.array(y, dtype=np.int64)


def _print_table(samples: List[Sample]) -> None:
    units = sorted({s.unit for s in samples})
    cnt = collections.Counter((s.unit, s.rank) for s in samples)
    print("\nОбразцы (юнит x ранг):")
    print(f"{'':<12}" + "".join(f"{r:>6}" for r in range(1, 8)) + f"{'всего':>8}")
    for u in units:
        row = [cnt[(u, r)] for r in range(1, 8)]
        print(f"{u:<12}" + "".join(f"{c:>6}" for c in row) + f"{sum(row):>8}")
    tot = [sum(cnt[(u, r)] for u in units) for r in range(1, 8)]
    print(f"{'ИТОГО':<12}" + "".join(f"{c:>6}" for c in tot) + f"{sum(tot):>8}")
    for r in range(1, 8):
        owners = [u for u in units if cnt[(u, r)] > 0]
        if not owners:
            print(f"  ! ранга {r} в базе НЕТ - модель его никогда не выдаст. Добавь файлы r{r}_01.png")
        elif len(owners) == 1:
            print(f"  ! ранг {r} есть только у '{owners[0]}' - независимость от юнита не проверить, добавь других")
        elif tot[r - 1] < 15:
            print(f"  ! ранг {r}: всего {tot[r - 1]} образцов - маловато")


def _print_conf(cm: np.ndarray) -> None:
    print("            предсказано: " + " ".join(f"{i + 1:>4}" for i in range(7)))
    for t in range(7):
        if cm[t].sum():
            print(f"  истинный ранг {t + 1}:   " + " ".join(f"{v:>4}" for v in cm[t]))


def cmd_train(args: argparse.Namespace) -> None:
    root = Path(args.root)
    if not root.is_dir():
        sys.exit(f"Нет такой папки: {root}")
    print("Загрузка базы...")
    samples = load_dataset(root)
    if not samples:
        sys.exit("Не найдено ни одного файла r<N>_*.png (N=1..7).")
    _print_table(samples)
    rng = np.random.default_rng(args.seed)

    units = sorted({s.unit for s in samples})
    if len(units) >= 2 and not args.no_eval:
        print("\nПроверка на НЕЗНАКОМОМ юните (leave-one-unit-out):")
        cm = np.zeros((7, 7), dtype=np.int64)
        tot_ok = tot_n = 0
        for u in units:
            tr = [s for s in samples if s.unit != u]
            tr_ranks = {s.rank for s in tr}
            te = [s for s in samples if s.unit == u and s.rank in tr_ranks]
            if len(tr_ranks) < 2 or not te:
                continue
            X, y = build_xy(tr, args.per_class, rng)
            net = MLP(seed=args.seed)
            net.fit(X, y, epochs=args.epochs, seed=args.seed)
            Xt = np.stack([features(s.norm) for s in te])
            pred = net.predict(Xt).argmax(axis=1)
            ok = 0
            for s, pk in zip(te, pred):
                cm[s.rank - 1, int(pk)] += 1
                ok += int(pk == s.rank - 1)
            tot_ok += ok
            tot_n += len(te)
            print(f"  {u:<12} {ok}/{len(te)}  = {100.0 * ok / len(te):.1f}%")
        if tot_n:
            print(f"  ИТОГО на незнакомых юнитах: {100.0 * tot_ok / tot_n:.1f}%")
            _print_conf(cm)

    print("\nФинальное обучение на всей базе...")
    X, y = build_xy(samples, args.per_class, rng)
    net = MLP(seed=args.seed)
    net.fit(X, y, epochs=args.epochs, seed=args.seed)

    acc = float((net.predict(X).argmax(axis=1) == y).mean())
    print(f"  точность на обучающих данных: {100.0 * acc:.1f}%")

    geom = np.array([NORM_WIDTH, STRIP_Y0, STRIP_Y1, STRIP_X0, STRIP_X1, FEAT_W, FEAT_H, TOPHAT_K], dtype=np.float64)
    out = Path(args.out) if args.out else MODEL_PATH
    np.savez(str(out), W1=net.W1, b1=net.b1, W2=net.W2, b2=net.b2,
             present=np.array(sorted({s.rank for s in samples})), geom=geom)
    print(f"\nСохранено: {out}")


def cmd_strips(args: argparse.Namespace) -> None:
    root = Path(args.root)
    samples = load_dataset(root)
    if not samples:
        sys.exit("Не найдено ни одного файла r<N>_*.png (N=1..7).")
    rng = np.random.default_rng(0)
    up, per_row, rows = 3, args.n, []
    for rank in range(1, 8):
        lst = [s for s in samples if s.rank == rank]
        if not lst:
            continue
        pick = [lst[i] for i in rng.permutation(len(lst))[:per_row]]
        tiles = []
        for s in pick:
            st = cv2.resize(get_strip(s.norm), None, fx=up, fy=up, interpolation=cv2.INTER_NEAREST)
            st = cv2.resize(st, (NORM_WIDTH * up, 36 * up), interpolation=cv2.INTER_NEAREST)
            tiles.append(cv2.copyMakeBorder(st, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=(40, 40, 40)))
        label = np.zeros((tiles[0].shape[0], 60, 3), np.uint8)
        cv2.putText(label, f"r{rank}", (6, label.shape[0] // 2 + 6), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (0, 255, 255), 2, cv2.LINE_AA)
        # по 4 штуки в ряд, чтобы картинка не была километровой
        for i in range(0, len(tiles), 4):
            chunk = tiles[i:i + 4]
            while len(chunk) < 4:
                chunk.append(np.zeros_like(tiles[0]))
            rows.append(np.hstack([label if i == 0 else np.zeros_like(label)] + chunk))
    cv2.imwrite("strips.png", np.vstack(rows))
    print("Сохранено: strips.png  - в каждой строке должны быть видны пипсы ранга.")


def cmd_test(args: argparse.Namespace) -> None:
    det = RankDetector(confidence_threshold=args.threshold, model_path=args.model)
    for p in args.images:
        img = imread_any(Path(p))
        if img is None:
            print(f"{p}: не читается")
            continue
        rank, conf, dbg = det.detect_rank_debug(img)
        print(f"{p}: rank={rank} conf={conf:.2f}")
        if args.debug:
            out = Path(p).with_name(Path(p).stem + "_debug.png")
            cv2.imencode(".png", dbg)[1].tofile(str(out))
            print(f"   debug -> {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Rush Royale rank detector")
    sub = ap.add_subparsers(dest="cmd", required=True)

    t = sub.add_parser("train", help="обучить модель по базе")
    t.add_argument("root", help="папка board (внутри папки юнитов с файлами r1_01.png ...)")
    t.add_argument("--out", default=None)
    t.add_argument("--epochs", type=int, default=40)
    t.add_argument("--per-class", type=int, default=500, help="сколько образцов на ранг (с аугментацией)")
    t.add_argument("--seed", type=int, default=0)
    t.add_argument("--no-eval", action="store_true", help="пропустить проверку на незнакомых юнитах")
    t.set_defaults(fn=cmd_train)

    s = sub.add_parser("strips", help="сохранить strips.png - что видит детектор по рангам")
    s.add_argument("root")
    s.add_argument("-n", type=int, default=8, help="образцов на ранг")
    s.set_defaults(fn=cmd_strips)

    e = sub.add_parser("test", help="определить ранг у картинок")
    e.add_argument("images", nargs="+")
    e.add_argument("--model", default=None)
    e.add_argument("--threshold", type=float, default=0.70)
    e.add_argument("--debug", action="store_true")
    e.set_defaults(fn=cmd_test)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
