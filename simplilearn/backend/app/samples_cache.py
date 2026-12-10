"""Pre-cached responses for built-in demo samples so demo clicks use zero IBM tokens."""
import hashlib
from . import prompts as P

AI_TEXT = (
    "Artificial intelligence is the science of building computer systems that can perform tasks that usually require "
    "human thinking, such as reading text, recognizing speech, spotting objects in photos, and making decisions. "
    "Early computer programs followed strict step-by-step instructions written by programmers. If an unexpected "
    "situation appeared, those rigid programs failed. Modern artificial intelligence works differently because it "
    "learns patterns directly from large collections of examples called training data. During training, the system "
    "adjusts internal numbers to reduce errors until it can predict good answers on brand-new inputs it has never "
    "seen before. Everyday tools like voice assistants, language translators, spam filters, and map navigation all "
    "rely on artificial intelligence. However, these systems do not truly understand the world the way people do. "
    "They can make confident mistakes or repeat unfair bias hidden inside their training data, so human checking "
    "and responsible design remain essential whenever AI helps make real-world decisions."
)

ML_TEXT = (
    "Machine learning is a branch of artificial intelligence where computers improve at a task through experience "
    "with data rather than being explicitly programmed with fixed rules. There are three main styles of machine "
    "learning. In supervised learning, a model studies thousands of labeled examples, such as emails already marked "
    "as spam or normal, and learns how to classify new messages accurately. During training, an optimization method "
    "called gradient descent adjusts the model weights step by step to lower a mathematical error score known as "
    "the loss function. In unsupervised learning, there are no labels, so the algorithm groups similar items "
    "together on its own, like sorting shoppers by buying habits. In reinforcement learning, an agent learns by "
    "trial and error, earning rewards for good choices and penalties for bad ones. One major risk in machine "
    "learning is overfitting, which happens when a model memorizes noise in training examples instead of learning "
    "patterns that work on fresh data."
)

SAMPLE_CACHE = {
    AI_TEXT: {
        "summary": (
            "Artificial intelligence builds computer systems capable of human-like tasks such as reading text, "
            "recognizing speech, identifying images, and making decisions. Unlike early rule-based software, modern AI "
            "learns patterns from large training datasets by tuning internal parameters to minimize mistakes on new inputs. "
            "It powers everyday tools like voice assistants, translators, spam filters, and navigation apps. Because AI "
            "lacks true human understanding and can inherit bias or make confident errors from data, human oversight "
            "remains essential."
        ),
        "levels": {
            "beginner": (
                "Artificial intelligence teaches computers to do jobs that usually need a human brain, like reading, "
                "listening, and spotting pictures. Old computer programs had to follow exact rules step by step. When "
                "something surprising happened, they got stuck. Today's smart programs learn by studying huge piles of "
                "examples, just like practicing math problems. They tweak their guesses until they get good at new "
                "questions. You already use AI in voice helpers, spam blockers, and map apps. Still, computers do not "
                "really understand feelings or the world, and they can copy mistakes from their examples, so people "
                "still need to double-check important choices."
            ),
            "intermediate": (
                "Artificial intelligence (AI) focuses on creating software that handles tasks normally requiring human "
                "cognition, including language processing, image recognition, and decision-making. Traditional programs "
                "relied on fixed, hand-coded rules that broke on unfamiliar cases. By contrast, modern AI learns patterns "
                "from training data (large sets of examples). During training, the system adjusts internal parameters "
                "(weights) to minimize prediction errors on unseen inputs. Common everyday applications include voice "
                "assistants, translation tools, spam filters, and navigation apps. Because AI lacks genuine human "
                "comprehension and can reproduce biases present in its data, human oversight remains vital."
            ),
            "advanced": (
                "Artificial intelligence encompasses computational methods for automating cognitive tasks such as "
                "perception, natural language processing, and decision-making. Whereas classical rule-based systems "
                "failed outside predefined heuristics, modern statistical AI induces decision boundaries directly from "
                "training corpora. Iterative parameter optimization minimizes empirical error to support generalization "
                "on out-of-sample inputs, powering translation, speech interfaces, filtering, and routing systems. "
                "Nevertheless, statistical pattern matching lacks semantic grounding, exhibits confident hallucinations, "
                "and propagates dataset biases, necessitating human-in-the-loop verification for high-stakes deployment."
            ),
            "expert": (
                "Modern artificial intelligence shifts from brittle, explicitly encoded symbolic rules toward "
                "data-driven statistical function approximation across perception, language, and decision domains. "
                "Through iterative optimization over large training distributions, parameterized models minimize loss "
                "to generalize to unseen inputs in applications spanning assistants, translation, filtering, and routing. "
                "Despite strong empirical performance, these architectures lack causal world models, remain vulnerable "
                "to confident out-of-distribution failures, and inherit structural dataset biases—requiring rigorous "
                "human oversight and governance in consequential deployments."
            ),
        },
        "concepts": {
            "nodes": [
                {"id": "c1", "label": "Artificial Intelligence", "prereq": []},
                {"id": "c2", "label": "Fixed Rules", "prereq": ["c1"]},
                {"id": "c3", "label": "Training Data", "prereq": ["c1"]},
                {"id": "c4", "label": "Pattern Learning", "prereq": ["c3"]},
                {"id": "c5", "label": "Predictions", "prereq": ["c4"]},
                {"id": "c6", "label": "Bias & Review", "prereq": ["c5"]},
            ]
        },
        "practice": {
            "summary": (
                "Modern AI learns patterns from training data instead of fixed rules. "
                "It adjusts internal numbers to generalize to new inputs, powers tools like voice assistants and spam filters, "
                "and still requires human review because it can make mistakes or inherit data bias."
            ),
            "flashcards": [
                {"q": "How does modern AI differ from early computer programs?", "a": "Early programs followed fixed programmer rules; modern AI learns patterns from training data."},
                {"q": "What is training data?", "a": "Large collections of examples used by an AI system to learn patterns and reduce errors."},
                {"q": "Name three everyday tools powered by AI.", "a": "Voice assistants, language translators, spam filters, and map navigation."},
                {"q": "Why is human review still essential for AI?", "a": "AI lacks true understanding and can make confident mistakes or repeat bias from its training data."},
            ],
            "mcqs": [
                {"q": "How do modern AI systems learn to make predictions?", "options": ["By finding patterns in training data", "By memorizing fixed manual rules only", "By avoiding numerical adjustments", "By disabling error checks"], "answer": 0},
                {"q": "What happens when early rule-based programs face an unexpected situation?", "options": ["They automatically retrain themselves", "They fail because rules are rigid", "They translate the input to speech", "They remove bias from data"], "answer": 1},
                {"q": "Why can AI repeat unfair bias?", "options": ["Because bias may exist in its training data", "Because CPUs run too slowly", "Because it has human emotions", "Because it ignores all examples"], "answer": 0},
            ],
        },
    },
    ML_TEXT: {
        "summary": (
            "Machine learning is a subfield of artificial intelligence where systems learn from data instead of relying "
            "on fixed rules. It has three main paradigms: supervised learning (learning from labeled examples using "
            "gradient descent to minimize a loss function), unsupervised learning (grouping unlabeled data by similarity), "
            "and reinforcement learning (learning through trial-and-error rewards and penalties). A key challenge is "
            "overfitting, where a model memorizes training noise and performs poorly on new data."
        ),
        "levels": {
            "beginner": (
                "Machine learning is a type of AI where computers get better by practicing with data instead of following "
                "fixed rules. There are three main ways computers learn. First, in supervised learning, the computer "
                "studies labeled examples—like emails marked spam or safe—and slowly adjusts its settings to make fewer "
                "mistakes. Second, in unsupervised learning, there are no labels, so the computer sorts similar things "
                "into groups on its own. Third, in reinforcement learning, the computer tries things out and gets "
                "rewards for good moves and penalties for bad ones. One big trap is overfitting, where the computer "
                "memorizes practice tricks instead of really learning for new tests."
            ),
            "intermediate": (
                "Machine learning is a subfield of AI in which algorithms improve from data rather than explicit rule "
                "coding. It spans three main paradigms. In supervised learning, models train on labeled examples (such as "
                "emails tagged as spam or normal) using gradient descent (an iterative step-by-step method) to minimize "
                "a loss function (error score). In unsupervised learning, algorithms discover groupings inside unlabeled "
                "data, such as customer segments. In reinforcement learning, an agent learns through trial and error via "
                "rewards and penalties. A key pitfall is overfitting (memorizing noise instead of generalizing to new data)."
            ),
            "advanced": (
                "Machine learning enables models to induce predictive behavior from empirical data rather than static "
                "rule specifications. It comprises three primary paradigms: supervised learning on labeled datasets via "
                "gradient descent minimization of a loss function; unsupervised learning, which clusters unlabeled "
                "distributions by structural similarity; and reinforcement learning, where an agent optimizes sequential "
                "decisions from reward and penalty feedback. A central generalization failure is overfitting, in which "
                "model capacity fits stochastic training noise rather than the underlying data-generating process."
            ),
            "expert": (
                "Machine learning formalizes data-driven induction across three principal regimes: supervised learning, "
                "optimizing parameterized hypotheses over labeled samples via gradient-based loss minimization; "
                "unsupervised learning, recovering latent cluster or manifold structure from unlabeled inputs; and "
                "reinforcement learning, maximizing expected cumulative reward through sequential environment interaction. "
                "Achieving out-of-sample generalization requires controlling hypothesis complexity to prevent overfitting "
                "to finite-sample noise."
            ),
        },
        "concepts": {
            "nodes": [
                {"id": "c1", "label": "Machine Learning", "prereq": []},
                {"id": "c2", "label": "Supervised Learning", "prereq": ["c1"]},
                {"id": "c3", "label": "Gradient Descent", "prereq": ["c2"]},
                {"id": "c4", "label": "Unsupervised Learning", "prereq": ["c1"]},
                {"id": "c5", "label": "Reinforcement Learning", "prereq": ["c1"]},
                {"id": "c6", "label": "Overfitting", "prereq": ["c3"]},
            ]
        },
        "practice": {
            "summary": (
                "Machine learning learns from data via three styles: supervised (labeled examples + gradient descent), "
                "unsupervised (grouping unlabeled items), and reinforcement (trial and error with rewards). "
                "Watch out for overfitting, when a model memorizes training noise."
            ),
            "flashcards": [
                {"q": "What is supervised learning?", "a": "Learning from labeled examples (like spam vs. normal emails) to classify new inputs."},
                {"q": "What does gradient descent do?", "a": "It adjusts model weights step by step to reduce the loss function error score."},
                {"q": "How does unsupervised learning work?", "a": "It finds groupings in unlabeled data on its own, such as customer buying habits."},
                {"q": "What is overfitting?", "a": "Memorizing noise in training data instead of learning general patterns for fresh data."},
            ],
            "mcqs": [
                {"q": "Which learning style uses rewards and penalties through trial and error?", "options": ["Supervised learning", "Unsupervised learning", "Reinforcement learning", "Rule-based coding"], "answer": 2},
                {"q": "What is the goal of gradient descent during training?", "options": ["Increase training noise", "Lower the loss function error score", "Delete labeled examples", "Skip weight updates"], "answer": 1},
                {"q": "What happens when a model overfits?", "options": ["It generalizes well to unseen data", "It memorizes noise and performs poorly on fresh data", "It removes all model weights", "It converts labels to clusters"], "answer": 1},
            ],
        },
    },
}

def seed_caches(summary_cache: dict, part_cache: dict, part_key_fn, concept_cache: dict, practice_cache: dict):
    for text, data in SAMPLE_CACHE.items():
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        summary_cache[h] = data["summary"]
        concept_cache[h] = data["concepts"]
        for lv, rewritten in data["levels"].items():
            # Cache both /api/simplify and /api/part keys for English
            part_cache[part_key_fn(f"full:{lv}:en", text)] = {"text": rewritten, "warning": None}
            part_cache[part_key_fn(f"{lv}:en", text)] = {"text": rewritten, "warning": None}
            practice_cache[f"{h}|{lv}"] = data["practice"]
