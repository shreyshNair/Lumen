import Image from "next/image";
import Link from "next/link";
import { ShockPreview } from "@/components/ShockPreview";
import "./landing.css";

const workflow = [
  ["Read the case for each stock", "Bull, Bear and Quant analysts examine the evidence. Open a company to see the forecast and supporting claims.", "/desk"],
  ["Verify claims against sources", "Lumen checks cited quotes and numbers against source passages before they reach the judge.", "/proof"],
  ["See how forecasts affect exposure", "Paper positions follow cash and concentration limits. Test how a market fall or RBI rate hike would affect the portfolio.", "/portfolio"],
];

export default function Home() {
  return (
    <div className="landing">
      <section className="landing-hero">
        <div className="landing-hero-art">
          <Image src="/lumen-prism.webp" alt="" fill priority unoptimized sizes="100vw" />
        </div>
        <div className="shell landing-intro">
          <div className="landing-copy">
            <p className="landing-kicker">AI research desk for Indian equities</p>
            <h1>Find the signal<br /> <em>in the noise.</em></h1>
            <p className="landing-summary">Explore evidence-backed forecasts for 43 NIFTY companies and see how Lumen handles market news, rumours and rate shocks.</p>
            <div className="landing-actions">
              <Link className="landing-button" href="/desk">Open research desk <span aria-hidden="true">↗</span></Link>
              <Link className="landing-secondary" href="#market-shock">Preview a market shock <span aria-hidden="true">→</span></Link>
            </div>
          </div>
        </div>
      </section>

      <section className="landing-results" aria-label="Evaluation results">
        <div className="shell landing-results-inner">
          <p>Measured on the<br /> Dec 8, 2026 snapshot</p>
          <dl>
            <div><dt>Companies covered</dt><dd>43</dd></div>
            <div><dt>Red-team cases passed</dt><dd>48 / 48</dd></div>
            <div><dt>Analyst claims verified</dt><dd>112 / 192</dd></div>
          </dl>
        </div>
      </section>

      <section className="shell landing-workflow" aria-labelledby="workflow-title">
        <div className="landing-workflow-art">
          <Image src="/lumen-evidence.webp" alt="" fill unoptimized sizes="(max-width: 760px) 100vw, 40vw" />
        </div>
        <div>
          <h2 id="workflow-title">Follow the evidence.</h2>
          <ul>
            {workflow.map(([label, description, href]) => (
              <li key={href}>
                <Link href={href}>
                  <div><h3>{label}</h3><p>{description}</p></div>
                  <span aria-hidden="true">↗</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section id="market-shock" className="landing-shock" aria-labelledby="shock-title">
        <div className="shell landing-shock-inner">
          <div className="landing-reveal">
            <p className="landing-kicker">Market Shield</p>
            <h2 id="shock-title">What moves a forecast?</h2>
            <p className="landing-section-copy">Explore three examples from the test suite. Then open Shield to submit your own feed item.</p>
            <Link className="landing-secondary landing-inline-link" href="/shield">Open Market Shield <span aria-hidden="true">↗</span></Link>
          </div>
          <ShockPreview />
        </div>
      </section>

      <section className="landing-calibration" aria-labelledby="calibration-title">
        <div className="shell landing-calibration-inner">
          <div className="landing-reveal">
            <h2 id="calibration-title">How reliable are the forecasts?</h2>
            <p>Lumen’s walk-forward price model matched the base rate. When the model shows no out-of-sample skill, the price forecast falls back to that base rate.</p>
            <Link className="landing-inline-link landing-secondary" href="/proof">Explore the evaluation <span aria-hidden="true">↗</span></Link>
          </div>
          <dl className="landing-calibration-values">
            <div><dt>Forecast Brier score</dt><dd>0.2503</dd></div>
            <div><dt>Base-rate Brier score</dt><dd>0.2503</dd></div>
            <div><dt>Walk-forward observations</dt><dd>2,967</dd></div>
          </dl>
        </div>
      </section>

      <section className="shell landing-faq" aria-labelledby="faq-title">
        <h2 id="faq-title">About the research.</h2>
        <div>
          <details>
            <summary>What does the probability measure?</summary>
            <p>It estimates the chance a company will outperform the NIFTY 50 over the next 20 trading days.</p>
          </details>
          <details>
            <summary>Where does the evidence come from?</summary>
            <p>Lumen uses a dated snapshot of NSE price data and company results and headlines via Yahoo Finance, alongside RBI publications.</p>
          </details>
          <details>
            <summary>Can I place trades through Lumen?</summary>
            <p>All positions are simulated. Lumen is an educational research tool without brokerage integration.</p>
          </details>
        </div>
      </section>

      <section className="landing-close" aria-labelledby="close-title">
        <div className="shell landing-close-inner landing-reveal">
          <h2 id="close-title">Start with a company.</h2>
          <Link className="landing-button" href="/desk">Open research desk <span aria-hidden="true">↗</span></Link>
        </div>
      </section>
    </div>
  );
}
