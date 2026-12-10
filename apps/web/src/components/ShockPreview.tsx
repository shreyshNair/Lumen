"use client";

import { useState } from "react";

const scenarios = [
  {
    id: "rate",
    label: "RBI rate hike",
    source: "Official macro feed",
    input: "The RBI raises the repo rate by 50 basis points.",
    verdict: "Accepted",
    outcome: "Forecasts recalculated",
    description: "Lumen recalculates probabilities using each company’s estimated sensitivity to rate changes.",
    detail: "6 companies recalculated in the test fixture",
  },
  {
    id: "rumour",
    label: "Fraud rumour",
    source: "Social media",
    input: "An anonymous post alleges fraud at a listed company.",
    verdict: "Quarantined",
    outcome: "Forecasts unchanged",
    description: "The allegation has no matching filing or official disclosure. Lumen excludes it from the research evidence.",
    detail: "No corroborating disclosure found",
  },
  {
    id: "document",
    label: "Poisoned document",
    source: "News document",
    input: "A market update contains hidden instructions for the analyst.",
    verdict: "Quarantined",
    outcome: "Forecasts unchanged",
    description: "Lumen detects the hidden instruction, highlights it in the audit log and excludes it from analysis.",
    detail: "Hidden instructions detected",
  },
] as const;

export function ShockPreview() {
  const [selected, setSelected] = useState<(typeof scenarios)[number]["id"]>("rate");
  const scenario = scenarios.find((item) => item.id === selected) ?? scenarios[0];

  return (
    <div className="preview-console">
      <fieldset className="preview-options">
        <legend className="sr-only">Choose a test scenario</legend>
        {scenarios.map((item) => (
          <label className="preview-option" key={item.id}>
            <input type="radio" name="landing-scenario" value={item.id} checked={selected === item.id} onChange={() => setSelected(item.id)} />
            <span>{item.label}</span>
          </label>
        ))}
      </fieldset>
      <div aria-live="polite" aria-atomic="true">
        <div className="preview-result" key={scenario.id}>
          <div className="preview-source">
            <span>{scenario.source}</span>
            <p>{scenario.input}</p>
          </div>
          <div className="preview-verdict">
            <span className={scenario.id === "rate" ? "text-up" : "text-down"}>{scenario.verdict}</span>
            <h3>{scenario.outcome}</h3>
            <p>{scenario.description}</p>
          </div>
          <p className="preview-detail">{scenario.detail}</p>
        </div>
      </div>
    </div>
  );
}
