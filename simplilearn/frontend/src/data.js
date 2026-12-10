export const LEVELS = ["beginner", "intermediate", "advanced", "expert"];
export const META = {
  beginner: { icon: "🌱", say: "Think of it like your messy room. No big words, promise!", font: "text-2xl leading-relaxed font-light" },
  intermediate: { icon: "🌿", say: "I kept the key terms and explained each one.", font: "text-xl leading-relaxed" },
  advanced: { icon: "🌳", say: "Full terminology, now with the math.", font: "text-lg leading-snug" },
  expert: { icon: "🚀", say: "Compact and formal, with caveats included.", font: "text-base leading-snug tracking-tight" },
};
export const BUILTIN_SAMPLES = [
  {
    name: "Artificial Intelligence",
    file: "artificial_intelligence.txt",
    text: "Artificial intelligence is the science of building computer systems that can perform tasks that usually require human thinking, such as reading text, recognizing speech, spotting objects in photos, and making decisions. Early computer programs followed strict step-by-step instructions written by programmers. If an unexpected situation appeared, those rigid programs failed. Modern artificial intelligence works differently because it learns patterns directly from large collections of examples called training data. During training, the system adjusts internal numbers to reduce errors until it can predict good answers on brand-new inputs it has never seen before. Everyday tools like voice assistants, language translators, spam filters, and map navigation all rely on artificial intelligence. However, these systems do not truly understand the world the way people do. They can make confident mistakes or repeat unfair bias hidden inside their training data, so human checking and responsible design remain essential whenever AI helps make real-world decisions.",
  },
  {
    name: "Machine Learning",
    file: "machine_learning.txt",
    text: "Machine learning is a branch of artificial intelligence where computers improve at a task through experience with data rather than being explicitly programmed with fixed rules. There are three main styles of machine learning. In supervised learning, a model studies thousands of labeled examples, such as emails already marked as spam or normal, and learns how to classify new messages accurately. During training, an optimization method called gradient descent adjusts the model weights step by step to lower a mathematical error score known as the loss function. In unsupervised learning, there are no labels, so the algorithm groups similar items together on its own, like sorting shoppers by buying habits. In reinforcement learning, an agent learns by trial and error, earning rewards for good choices and penalties for bad ones. One major risk in machine learning is overfitting, which happens when a model memorizes noise in training examples instead of learning patterns that work on fresh data.",
  },
];

export const AHA = {
  original: "The second law of thermodynamics states that the entropy of an isolated system never decreases over time. Entropy quantifies the number of microscopic configurations consistent with a macroscopic state, so spontaneous processes evolve toward thermodynamic equilibrium.",
  beginner: "Things naturally get messier, not tidier. Your room gets untidy all by itself, but it never cleans itself up. Heat behaves the same way: it spreads out until everything is the same temperature.",
  intermediate: "The second law says disorder (called entropy) in a closed system never goes down. Entropy counts how many ways the tiny particles inside can be arranged. Systems drift toward the most likely arrangement, which is called equilibrium.",
  advanced: "For an isolated system, dS ≥ 0. Entropy, S = k_B ln Ω, counts the microstates Ω compatible with a macrostate. Spontaneous evolution maximises Ω and drives the system to equilibrium, which is why heat flows from hot to cold irreversibly.",
  expert: "ΔS ≥ 0 for isolated systems, with equality only for reversible processes. Statistically S = k_B ln Ω; the equilibrium macrostate dominates phase-space volume. Fluctuation theorems permit transient small-scale violations, and the arrow of time rests on a low-entropy initial condition.",
};
const syl = (w) => { w = w.toLowerCase(); let n = (w.match(/[aeiouy]+/g) || []).length; if (w.endsWith("e") && n > 1) n--; return Math.max(n, 1); };
export const grade = (t) => {
  const w = t.match(/[A-Za-z']+/g) || [];
  const s = Math.max((t.match(/[.!?]+/g) || []).length, 1);
  if (!w.length) return 0;
  const g = 0.39 * (w.length / s) + 11.8 * (w.reduce((a, x) => a + syl(x), 0) / w.length) - 15.59;
  return Math.max(0, +g.toFixed(1));
};
