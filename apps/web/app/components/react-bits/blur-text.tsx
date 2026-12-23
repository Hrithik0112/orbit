"use client";

// Adapted from React Bits Blur Text by David Haz.
// https://github.com/DavidHDev/react-bits — see LICENSE.md in this directory.
import { motion, useReducedMotion } from "motion/react";

export function BlurText({ text, className = "" }: { text: string; className?: string }) {
  const reducedMotion = useReducedMotion();
  return <span className={`blur-text ${className}`}>
    <span className="sr-only">{text}</span>
    {text.split(" ").map((word, index) => <motion.span
      key={`${index}-${word}`}
      aria-hidden="true"
      initial={false}
      whileInView={{ opacity: [0.35, 1], filter: ["blur(8px)", "blur(0px)"], y: [12, 0] }}
      viewport={{ once: true }}
      transition={{ duration: reducedMotion ? 0 : 0.65, delay: reducedMotion ? 0 : index * 0.07 }}
    >{word}{" "}</motion.span>)}
  </span>;
}
