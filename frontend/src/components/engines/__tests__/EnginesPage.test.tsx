import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { EnginesPage } from "../EnginesPage";

const engine = (name: string, interval: string, extra = {}) => ({
  name, interval, enabled: true, live: false, last_cycle: null, last_error: "",
  stats: { total: 0, tracking: 0, wins: 0, losses: 0, expired: 0, avg_r: 0, executed: 0 },
  model: { trained: false, meta: {}, last_report: {} }, ...extra,
});

afterEach(() => vi.unstubAllGlobals());

function stub() {
  vi.stubGlobal("fetch", vi.fn().mockImplementation(async (path: string) =>
    new Response(JSON.stringify(path.endsWith("/research")
      ? [engine("scalp", "5m", { research_only: true })]
      : [engine("breakout", "15m")]))));
}

describe("Engines page", () => {
  it("shows a research engine with no live switch beside the tradable engines", async () => {
    stub();
    render(<EnginesPage />);
    expect(await screen.findByText(/research only: cannot place trades/i)).toBeInTheDocument();
    // One live switch in total: breakout's. Scalp has only its generate switch.
    expect(await screen.findAllByRole("switch", { name: /^live$/i })).toHaveLength(1);
    expect(screen.getAllByRole("switch", { name: /generate/i })).toHaveLength(2);
    expect(screen.getByText(/fades a heavy flush/i)).toBeInTheDocument();
  });
});
