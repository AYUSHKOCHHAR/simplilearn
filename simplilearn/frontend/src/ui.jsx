import { motion } from "framer-motion";

export const Card = ({ className = "", children }) => (
  <div className={`rounded-3xl border border-slate-200 dark:border-white/10 bg-white dark:bg-white/5 backdrop-blur p-5 md:p-6 ${className}`}>{children}</div>
);

export function Dial({ value, onChange }) {
  return (
    <div>
      <input type="range" min="0" max="3" step="1" value={value} onChange={(e) => onChange(+e.target.value)} className="dial w-full" aria-label="Proficiency level" />
      <div className="flex justify-between mt-3 text-sm">
        {["🌱 Beginner", "🌿 Intermediate", "🌳 Advanced", "🚀 Expert"].map((t, i) => (
          <button key={t} onClick={() => onChange(i)} className={`transition ${i === value ? "font-bold text-ibm dark:text-mint scale-110" : "opacity-60 hover:opacity-100"}`}>{t}</button>
        ))}
      </div>
    </div>
  );
}

export function Mascot({ text }) {
  return (
    <div className="flex items-start gap-3">
      <motion.div key={text} initial={{ rotate: -12, scale: 0.8 }} animate={{ rotate: 0, scale: 1 }} className="text-5xl select-none" aria-hidden>🦉</motion.div>
      <div className="relative rounded-2xl bg-ibm text-white px-4 py-3 text-sm max-w-md shadow-lg"><b>Sage</b> says: {text}</div>
    </div>
  );
}

export const Toast = ({ msg }) => msg ? (
  <motion.div initial={{ y: 40, opacity: 0 }} animate={{ y: 0, opacity: 1 }} className="fixed bottom-6 left-1/2 -translate-x-1/2 z-50 bg-ink text-white rounded-full px-6 py-3 shadow-2xl border border-mint/50" role="status">{msg}</motion.div>
) : null;
