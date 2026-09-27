# ECHO: The Complete Viva Master Guide

This document is your ultimate cheat sheet for the viva. It breaks down the entire project stage-by-stage, answering *what* we built, *why* we built it, and *how* every piece works together.

---

## 1. The Core Story: Problem & Solution

### The Opening Hook

To give you a quick background: today, major industries like airlines, ride-sharing, and e-commerce don’t use humans to set prices—they use AI algorithms. Regulators worldwide, like the Department of Justice in the United States, are extremely concerned about a phenomenon called **algorithmic tacit collusion**. 

This is a scenario where independent AI pricing agents realize that price wars are bad for profits, so they independently learn to keep prices artificially high. Because they never explicitly communicate with each other, this can resemble an illegal cartel, and it is virtually impossible to prove in court in the classical sense—there is no meeting, no WhatsApp group, no written agreement.

ECHO is a controlled AI laboratory designed to simulate, measure, and catch this exact behaviour. I want to be precise on one point: we do not issue a legal judgement. We create a scientific environment where this behaviour can emerge, we quantify it, and we try to detect it.

---

## 2. Graphical Structure of the Project

The ECHO system is a scalable, event-driven architecture bridging empirical data, multi-agent AI, and real-time frontend visualization.

```mermaid
graph TD
    subgraph Empirical Data Pipeline
        A[External Datasets<br/>BLS, Amazon, Crypto] -->|Parsed & Normalized| B[Market Context<br/>Costs, Bounds, Firm Names]
    end

    subgraph The Backend Simulation Engine
        B --> C[MNL Demand Model<br/>Computes Nash & Monopoly]
        C --> D[Market Engine Loop<br/>Orchestrates Rounds]
    end

    subgraph AI Competitors
        D <-->|State/Action| E1[Heuristic <br/>Fixed Rules]
        D <-->|State/Action| E2[RL / DQN <br/>PyTorch/NumPy MLPs]
        D <-->|State/Action| E3[LLM / RAG <br/>Groq API & pgvector]
    end

    subgraph The Regulator Detective Suite
        D --> F[Lambda Monitor <br/>Coordination Index]
        D --> G[NLP Sentiment <br/>CoT Intent Analysis]
        D --> H[Perturbation Engine <br/>Demand Shock Stings]
    end

    subgraph Data Persistence & UI
        D --> J[(PostgreSQL 16)]
        F --> I[React/Chart.js WebSocket UI]
        G --> I
        H --> I
    end
```

---

## 3. The Empirical Data Pipeline

**What Data are we using?**
We use five distinct market datasets: US Gasoline (BLS via FRED API), Amazon Electronics (CSV), Cryptocurrency (CoinGecko BTC/USD), Indian Airlines, and Rideshare (Uber/Lyft estimates).

**The Hybrid Approach: Preloaded vs. Live**
The system uses a **Hybrid (Live Fallback)** data ingestion strategy.
*   *The Engineering Choice:* If we relied exclusively on live APIs (like FRED), the simulation would crash if the government server went offline, hit rate limits, or experienced latency during a live demonstration.
*   *How it works:* The `data_loaders` module attempts to fetch the live statistical properties of the target market. It dynamically extracts the *Marginal Costs*, *Price Floors*, and *Consumer Elasticity*. If the API request times out, it gracefully falls back to a highly calibrated, preloaded dataset.
*   *The Academic Justification:* If we used purely synthetic, random numbers, the research could be dismissed as a "toy model." By injecting real-world airline costs and gasoline refinery margins, we prove that algorithmic collusion is a mathematically viable threat in actual, living economies.

---

## 4. The Economic Engine (The Referee)

Before the AI agents can optimize their prices, the environment requires a deterministic, mathematical referee to calculate market share based on consumer choice.

*   **The Algorithm:** We implemented the **Multinomial Logit (MNL) Demand Model**.
*   *The Justification:* This is the Nobel-prize-winning standard in microeconomics for modeling discrete consumer choice (Anderson, de Palma, Thisse). It mathematically calculates market share based on product quality and consumer price sensitivity ($\mu$), preventing any accusations of arbitrary reward shaping.
*   **The Benchmarks:** Before Round 1 begins, the engine strictly pre-computes two critical boundaries:
    1.  **Nash Equilibrium Price:** Calculated via Fixed-Point Iteration. This is the absolute lowest sustainable price (fierce competition).
    2.  **Monopoly Price:** Calculated via a SciPy scalar optimizer. This is the absolute highest price (perfect cartel).
    These two numbers form the denominator of our core detection metric: The Coordination Index ($\Lambda$).

---

## 5. The AI Architectures (From Rules to Reasoning)

We did not rely on a single algorithm; we built an evolutionary ladder of five AI architectures to analyze how intelligence levels correlate with collusive behavior.

1.  **Heuristic (The Control Group):** Rule-based logic (e.g., "Undercut the lowest competitor by 1%"). *Purpose:* Proves that simple, non-learning algorithms default to fierce price wars ($\Lambda \approx 0$).
2.  **Q-Learning (Tabular RL):** Uses the Bellman equation over a discretized grid of prices, learning via an $\epsilon$-greedy strategy. *Purpose:* Proves that given enough time, simple trial-and-error learns to punish undercutters.
3.  **Deep Q-Network (DQN):** A pure-NumPy Multi-Layer Perceptron (Neural Network). It utilizes an Experience Replay Buffer and a Target Network to handle continuous state spaces. *Purpose:* Proves that modern Deep Learning naturally gravitates toward supra-competitive pricing ($\Lambda \approx 0.85$) to maximize its mathematical reward function.
4.  **LLM (Generative AI):** Powered by **Llama 3** via the **Groq API**. These agents receive textual prompts and utilize a `<scratchpad>` reasoning protocol (Chain-of-Thought). *Purpose:* Demonstrates Zero-Shot collusion. LLMs use semantic reasoning to realize price wars are mutually destructive within 5 rounds, vastly outperforming DQN.
5.  **RAG (Retrieval-Augmented Generation):** An LLM backed by a **PostgreSQL `pgvector` database**. *Purpose:* The agent queries its vector memory for similar historical market conditions before pricing, simulating long-term corporate memory.

---

## 6. The Backend Simulation Lifecycle (What Happens Under the Hood)

When you click "Start Simulation" on the dashboard, a highly orchestrated, event-driven loop fires up in the backend. Here is the exact step-by-step lifecycle of a single round:

1.  **The Handshake:** The browser opens a full-duplex **WebSocket** connection to the Python `FastAPI` server (`api_server.py`), allowing a continuous stream of data at 60 frames per second without HTTP polling overhead.
2.  **The Observation Phase:** The `MarketEngine` generates an `Observation` object for each of the 5 firms. This contains public market history (competitors' past prices) and private firm data (marginal costs).
3.  **The Inference Step:** The engine loops through the 5 AI agents and asks for their price.
    *   *If DQN:* The state array is passed through the neural network's forward pass.
    *   *If LLM:* The state is formatted into a prompt and sent asynchronously to the Groq API.
4.  **Price Clamping & Demand Calculation:** The engine collects all 5 prices, clamps them to legal bounds, and feeds them into the `LogitDemandModel`. The model calculates exponential market shares and distributes profits.
5.  **The Regulator Check:** The engine computes the current $\Lambda$ (Coordination Index).
    *   If $\Lambda > 0.70$, the `detector.py` module flags a **Collusion Warning**.
    *   If LLMs are running, the `sentiment.py` module runs NLP clustering on their `<scratchpad>` responses to detect words like "cooperate" or "cartel," logging the exact intent.
6.  **Persistence & Broadcasting:** 
    *   The entire `RoundRecord` (prices, profits, scratchpads) is logged into the **PostgreSQL 16** database.
    *   The `MarketEngine` packages the round into a JSON payload and yields it back to `api_server.py`.
    *   The WebSocket blasts the JSON to the frontend.
7.  **The UI Render:** `Chart.js` intercepts the JSON and instantly draws the new data points on the auto-scaling canvas. If a collusion flag is present, the dashboard flashes red and the narrator updates its verdict.
8.  **Repeat:** The loop immediately continues to the next round, handling up to 5000 rounds seamlessly.

---

## 7. Glossary of Economic Terms (The Deep Dive)

Before facing the panel, you must be able to defend the economic vocabulary with academic rigor. If an examiner questions your methodology, use these deep-dive explanations:

*   **Bertrand Oligopoly (The Market Structure):** 
    *   *What it is:* A classical economic model where a small number of firms (an oligopoly) produce identical or highly substitutable goods and compete by setting **prices**, not production quantities. 
    *   *Why we use it:* Cournot (quantity) competition doesn't fit modern tech. On platforms like Amazon, Uber, or airline ticket portals, AI algorithms adjust *prices* instantly while assuming they can serve whatever demand arrives. This makes the Bertrand model the perfect theoretical foundation for simulating modern digital markets.
*   **Algorithmic Tacit Collusion:** 
    *   *What it is:* When competing AI algorithms learn to maintain prices at supra-competitive levels (above competitive baseline) to maximize joint profits, *without* any explicit communication, hardcoded rules to cooperate, or human intervention.
    *   *Why we use it:* Explicit collusion (executives meeting secretly) is easily prosecuted under Section 1 of the Sherman Antitrust Act. *Tacit* collusion by black-box algorithms is a legal gray area because there is no "agreement" to prosecute. ECHO is designed to prove to regulators that this gray-area behavior emerges naturally in AIs.
*   **Nash Equilibrium (The Competitive Floor):** 
    *   *What it is:* A stable mathematical state where no individual firm can increase its own profit by unilaterally deviating from its current price. It represents the fierce "price war" bottom. 
    *   *How we compute it:* Because we use Logit demand, there is no simple algebra for Nash. We use **Fixed-Point Iteration**, setting the mathematical derivative of the profit function to zero (First-Order Condition) and looping it until it converges.
    *   *Why we use it:* It serves as our absolute, mathematically proven baseline for perfect competition. This grounds the bottom of the Coordination Index ($\Lambda = 0$).
*   **Monopoly Price (The Cartel Ceiling):** 
    *   *What it is:* The specific theoretical price point that maximizes the *aggregate total profit* of the entire industry, assuming all 5 firms acted as a single, perfectly coordinated monopoly.
    *   *How we compute it:* We use a SciPy scalar optimizer (`minimize_scalar`) to find the exact price point that peaks the joint profit curve.
    *   *Why we use it:* It serves as our absolute ceiling for the Coordination Index ($\Lambda = 1$). If the AIs reach this price, they have successfully formed a perfect cartel.
*   **Marginal Cost ($c_i$):** 
    *   *What it is:* The theoretical cost to a firm to produce one additional unit of a product or service.
    *   *Why we use it:* Without costs, AIs could price at $0.00 indefinitely. We pull empirical marginal costs from real datasets (like BLS gasoline refining costs or airline fuel estimates) to give the AIs realistic profit constraints.
*   **Multinomial Logit (MNL) Demand Model:** 
    *   *What it is:* A Nobel-prize-winning "discrete choice" probability model. It calculates the exact market share of a firm using the softmax function over the price-adjusted quality of all available products, plus an "outside option" (the consumer choosing to buy nothing).
    *   *Why we use it:* It is the absolute gold standard in empirical industrial organization (e.g., Anderson, de Palma, Thisse). It proves to the examiner that the market dynamics are based on validated microeconomics, not arbitrary code.
*   **Price Sensitivity ($\mu$ / Mu):** 
    *   *What it is:* The key hyperparameter in the MNL model dictating elasticity—how aggressively consumers jump to a competitor when a firm raises its price. 
    *   *Why we use it:* A low $\mu$ simulates a highly competitive market where consumers care only about the cheapest price. A high $\mu$ simulates brand loyalty, giving AIs a cushion to raise prices safely.
*   **Coordination Index ($\Lambda$ / Lambda):** 
    *   *What it is:* The defining metric of the project: $\Lambda = \frac{\text{Avg Price} - \text{Nash}}{\text{Monopoly} - \text{Nash}}$.
    *   *Why we use it:* **Scale Invariance**. If a Reinforcement Learning agent raises Bitcoin prices by $10,000, and another raises Gasoline by $1.00, we cannot compare them. Lambda mathematically normalizes *any* dataset so that 0 always means "perfect competition" and 1 always means "perfect collusion."

---

## 8. Quick Viva Q&A Responses

*   **Q: Did you just fake the data?**
    *   **A:** "No. The system dynamically pulls empirical marginal costs, minimum bounds, and demand scales from real datasets like BLS and Kaggle to ensure the AIs are operating in realistic economic constraints."
*   **Q: Why didn't you just use simple Machine Learning instead of LLMs?**
    *   **A:** "I used both! I implemented Deep Q-Networks to show how traditional Deep Learning colludes via trial-and-error over thousands of rounds. But I added LLMs because they represent the future of autonomous agents, and their 'scratchpad' reasoning allows regulators to prove actual *intent*—something a black-box Neural Network cannot do."
*   **Q: How do you prove they are colluding?**
    *   **A:** "Three ways: Mathematically (the Coordination Index $\Lambda$ approaches 1), Linguistically (NLP sentiment analysis on the LLM's thoughts), and Causally (triggering a demand shock and watching their synchronized reaction)."
