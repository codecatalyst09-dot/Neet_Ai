"use client";

import { useState } from "react";
import type { Letter, QuestionView } from "@neet/shared-types";
import { MathText } from "@/components/math-text";
import { Options } from "@/components/question";
import { Button } from "@/components/ui";

// NEET 2020, as printed in the question bank
const SAMPLE: QuestionView = {
  id: "sample", type: "numerical", origin: "pyq", show_original: false, original_url: null, figures: [],
  stem: "A ball is thrown vertically downward with a velocity of $20\\ \\mathrm{m\\,s^{-1}}$ from the top of a tower. It hits the ground after some time with a velocity of $80\\ \\mathrm{m\\,s^{-1}}$. The height of the tower is: $(g = 10\\ \\mathrm{m\\,s^{-2}})$",
  options: [["A", "$340\\ \\mathrm{m}$"], ["B", "$320\\ \\mathrm{m}$"], ["C", "$300\\ \\mathrm{m}$"], ["D", "$360\\ \\mathrm{m}$"]].map(([label, text]) => ({ label: label as Letter, text, figures: [] })),
};

export function TryOne() {
  const [pick, setPick] = useState<Letter | null>(null);
  return (
    <section aria-label="Sample question" className="rounded-xl bg-surface p-6 shadow-lift-2 sm:p-9">
      <div className="paper"><MathText text={SAMPLE.stem} /></div>
      <div className="mt-5"><Options q={SAMPLE} selected={pick} correct={pick ? ["C"] : undefined} onSelect={pick ? undefined : setPick} /></div>
      <div className="mt-5 min-h-24" aria-live="polite">
        {pick ? (
          <>
            <p className="font-semibold">{pick === "C" ? "+4" : "−1"}</p>
            <div className="text-muted"><MathText text={"From $v^2 = u^2 + 2gh$: $h = \\dfrac{80^2 - 20^2}{2 \\times 10} = 300\\ \\mathrm{m}$."} /></div>
            <Button size="sm" variant="ghost" className="-ml-3 mt-1" onClick={() => setPick(null)}>Try again</Button>
          </>
        ) : <p className="text-muted">Fill a bubble to answer. This one was asked in NEET 2020.</p>}
      </div>
    </section>
  );
}
