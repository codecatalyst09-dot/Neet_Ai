"use client";

import { MotionConfig } from "motion/react";

/** Everything animated with motion/react follows the visitor's reduced-motion setting. */
export const MotionRoot = ({ children }: { children: React.ReactNode }) => <MotionConfig reducedMotion="user">{children}</MotionConfig>;
