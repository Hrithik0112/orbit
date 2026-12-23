import Link from "next/link";
import { BlurText } from "./components/react-bits/blur-text";

export function Landing() {
  return <>
    <section className="landing-hero">
      <div className="hero-copy">
        <p className="eyebrow"><span className="status-dot" /> Marketing, with a clear direction</p>
        <h1><BlurText text="Good ideas." /><br /><span className="serif-line">In motion.</span></h1>
        <p className="hero-description">One thoughtful workspace to turn a campaign brief into approved content, connected journeys, and measurable experiments.</p>
        <div className="hero-actions"><a className="button-link" href="#get-started">Start your workspace <span aria-hidden="true">↗</span></a><a className="text-link" href="#how-it-works">Explore the workflow <span aria-hidden="true">↓</span></a></div>
        <p className="hero-footnote">Runs locally. Your approval at every launch.</p>
      </div>
      <div className="orbit-visual" aria-label="A campaign journey from brief to measured results">
        <div className="orbit-ring ring-one" /><div className="orbit-ring ring-two" /><div className="orbit-ring ring-three" />
        <div className="orbit-core"><span className="orbit-symbol">o</span></div>
        <div className="orbit-stage stage-brief"><span className="stage-icon">✳</span><div><small>The starting point</small><strong>Your campaign brief</strong></div></div>
        <div className="orbit-stage stage-approval"><span className="stage-icon">✓</span><div><small>You’re in control</small><strong>Review & approve</strong></div></div>
        <div className="orbit-stage stage-results"><span className="stage-icon">↗</span><div><small>Close the loop</small><strong>Measure & learn</strong></div></div>
        <span className="orbit-satellite satellite-one" /><span className="orbit-satellite satellite-two" />
        <p className="visual-caption">A little structure. A lot of possibility.</p>
      </div>
    </section>
    <section id="how-it-works" className="landing-workflow">
      <div className="section-heading"><p className="eyebrow">From the first thought to the next move</p><h2>A complete loop.<br /><span className="muted-heading">Room for your judgment.</span></h2></div>
      <div className="feature-grid">
        <article><span className="feature-icon" aria-hidden="true">✳</span><h3>Give ideas context.</h3><p>Bring your products, audiences, and approved claims together. Generate a plan and content grounded in your brief.</p></article>
        <article><span className="feature-icon" aria-hidden="true">⌘</span><h3>Shape the journey.</h3><p>Edit the workflow, review each revision, and approve the campaign before your local simulation begins.</p></article>
        <article><span className="feature-icon" aria-hidden="true">↗</span><h3>Learn what moves.</h3><p>Follow every step, compare experiment results, and review the evidence behind your next allocation.</p></article>
      </div>
    </section>
  </>;
}

export function LandingFooter() {
  return <footer className="site-footer"><Link href="/" className="logo"><span className="brand-mark" aria-hidden="true">o</span> orbit</Link><p>A clearer way from idea to impact.</p><a href="#get-started">Open your workspace ↗</a></footer>;
}
