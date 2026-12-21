# Empowering energy trading with MetDesk and NVIDIA Earth-2

Jussi Leinonen and colleagues, [NVIDIA Technical Blog, 30 July 2024](https://developer.nvidia.com/blog/empowering-energy-trading-with-metdesk-and-nvidia-earth-2/). The medium-range forecasting section reports timings for MetDesk’s 15-day forecasts.

```mermaid
flowchart LR
  A["Analysis reaches MetDesk"] -->|Within 5 minutes| B["Deterministic forecast"]
  B -->|Next 40 minutes| C["50 perturbed members"]
  C --> D["Ensemble statistics and power products"]
```

The original analysis and 50 perturbations supply 51 initial states. Figure 8 describes a separate acceleration test. NVIDIA reports reducing a 50-member workload from 45 minutes to two on four H100 processors. Neither timing establishes when a trader could retrieve the complete product. The first clock starts after upstream delivery, and the benchmark supplies no customer receipt time. [Delivery latency](../price-forecasting/operational-forecasting.md#delivery-latency)
