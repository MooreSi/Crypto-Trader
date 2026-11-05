import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { Account, OpenOrder } from "@/api/types";
import { PositionsCard } from "../PositionsCard";

const TRADE = {
  id: 45, engine: "reversal", coin: "ENA", direction: "short", status: "open", network: "mainnet",
  entry_price: 0.17338, size: 118, initial_size: 118, stop_loss: 0.17901, initial_stop: 0.17901,
  take_profits: [0.16606], tp_hit: 0, leverage: 1, risk_usd: 0.66, opened_at: 0, closed_at: null,
  close_price: null, close_reason: null, realised_pnl: 0, fees: 0, net_pnl: 0, r_achieved: null,
};

const order = (coin: string, kind: string): OpenOrder => ({
  coin, oid: 1, is_buy: true, size: 118, limit_price: 0.18, trigger_price: 0.179, reduce_only: true, kind,
});

const account = (open_orders: OpenOrder[]): Account => ({
  network: "mainnet", equity: 47, available: 25, margin_used: 21, day_start_equity: 47, day_pnl: 0,
  realised_today: 0, open_orders,
  positions: [
    { coin: "ENA", size: -118, entry_price: 0.17338, unrealised_pnl: 1, leverage: 1,
      liquidation_price: 0.33, margin_used: 21, direction: "short" },
    { coin: "HYPE", size: 1, entry_price: 30, unrealised_pnl: 0, leverage: 1, liquidation_price: null,
      margin_used: 30, direction: "long" },
  ],
} as Account);

async function rows(open_orders: OpenOrder[]) {
  vi.stubGlobal("fetch", vi.fn().mockImplementation(async () =>
    new Response(JSON.stringify([TRADE]), { status: 200 })));
  render(<PositionsCard acc={account(open_orders)} reload={() => {}} />);
  await screen.findByRole("button", { name: /close/i });
  return {
    ena: screen.getByRole("link", { name: "ENA" }).closest("tr")!,
    hype: screen.getByRole("link", { name: "HYPE" }).closest("tr")!,
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("Positions: a trade's stop must really be on the exchange", () => {
  it("warns when a tracked trade has no stop order", async () => {
    const { ena } = await rows([]);
    expect(within(ena).getByText(/no stop on exchange/i)).toBeInTheDocument();
  });

  it("does not warn when the stop order is there", async () => {
    const { ena } = await rows([order("ENA", "stop")]);
    expect(within(ena).queryByText(/no stop on exchange/i)).toBeNull();
  });

  it("does not take another coin's stop, or this coin's TP, for this trade's stop", async () => {
    const { ena } = await rows([order("HYPE", "stop"), order("ENA", "take_profit")]);
    expect(within(ena).getByText(/no stop on exchange/i)).toBeInTheDocument();
  });

  it("makes no claim about a position the app is not tracking", async () => {
    const { hype } = await rows([]);
    expect(within(hype).queryByText(/no stop on exchange/i)).toBeNull();
  });
});
