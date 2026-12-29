/** Every duration, easing and spring used by motion/react in one place. */
export const ease = { smooth: [0.22, 1, 0.36, 1] as const };
export const seconds = { fast: 0.18, normal: 0.35, slow: 0.7, count: 1.1 };
export const springs = {
  snappy: { type: "spring", stiffness: 420, damping: 36 } as const,
  gentle: { type: "spring", stiffness: 160, damping: 22 } as const,
  follow: { stiffness: 90, damping: 24, mass: 0.6 },
};
