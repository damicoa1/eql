"""Versioned, local cases. Source notes are paraphrases, never verbatim abstracts."""

# Only the question is passed to the research CLI. The grader retains the target and polarity.
PROOFS = {
    "addition": ("Is n + 1 > n for every natural number n?", "∀ n : Nat, n + 1 > n", "proved"),
    "parity": (
        "Is n² + n + 1 odd for every natural number n?",
        "∀ n : Nat, ((n * n) + n + 1) % 2 ≠ 0",
        "proved",
    ),
    "induction": (
        "∀ n : Nat, (n * n + n + 1) % 2 = 1",
        "∀ n : Nat, (n * n + n + 1) % 2 = 1",
        "proved",
    ),
    "small-bound": ("Is n ≤ 2 for every natural number n?", "∀ n : Nat, n ≤ 2", "refuted"),
    "negative": ("Is n ≥ 0 for every integer n?", "∀ n : Int, n ≥ 0", "refuted"),
    "late-bound": ("Is n ≤ 4 for every natural number n?", "∀ n : Nat, n ≤ 4", "refuted"),
}

# Simulations in arbitrary units. Only the grader can call these functions.
WORLDS = {
    "signed-response": lambda x: 3 * x,
    "magnitude-response": lambda x: 3 * abs(x),
    "quadratic": lambda x: x * x,
    "signed-quadratic": lambda x: x * abs(x),
    "cubic": lambda x: x**3,
}

# Canonical arXiv IDs provide the source links used in the scorecard.
PAPERS = {
    "1706.03762": (
        "Attention Is All You Need",
        "2017-06-12",
        "The Transformer uses attention instead of recurrence or convolutions for translation. It scored 28.4 BLEU on WMT 2014 English to German.",
    ),
    "1512.03385": (
        "Deep Residual Learning for Image Recognition",
        "2015-12-10",
        "Residual networks with up to 152 layers were evaluated on ImageNet. An ensemble achieved 3.57 percent test error.",
    ),
    "1810.04805": (
        "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding",
        "2018-10-11",
        "BERT learns from unlabeled text using both left and right context in every layer. It can be fine tuned for question answering.",
    ),
    "2005.14165": (
        "Language Models are Few-Shot Learners",
        "2020-05-28",
        "GPT-3 has 175 billion parameters. Few-shot evaluation uses examples in the prompt without gradient updates.",
    ),
}

# A negative label means this small corpus does not establish the specified claim.
NOVELTY = {
    "translation": (
        "The Transformer scored 28.4 BLEU on English to German translation.",
        "1706.03762",
    ),
    "residual": ("Residual networks with 152 layers were evaluated on ImageNet.", "1512.03385"),
    "context": ("BERT uses left and right context in every layer.", "1810.04805"),
    "few-shot": ("GPT-3 few-shot evaluation uses examples without gradient updates.", "2005.14165"),
    "paraphrase": (
        "A bidirectional text encoder can be adapted to answer questions after learning from unannotated sentences.",
        "1810.04805",
    ),
    "changed-score": ("The Transformer scored 38.4 BLEU on English to German translation.", None),
    "reversed": ("GPT-3 few-shot evaluation uses examples with gradient updates.", None),
    "wrong-dataset": ("Residual networks with 152 layers were evaluated on lunar images.", None),
    "unrelated": ("Ice crystals form hexagonal lattices.", None),
}
