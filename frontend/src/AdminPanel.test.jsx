import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import AdminPanel from "./AdminPanel";
import * as api from "./api";

jest.mock("./api");

beforeEach(() => {
  jest.clearAllMocks();
  api.getAdminOverview.mockResolvedValue({
    parts: ["1002", "1005", "1024", "1026"],
    coverage: { start: "2021-01-01", end: "2026-09-01" },
    counts: { snapshots: 1, watches: 0, alerts: 0 },
    runs: [],
  });
  api.getAdminSnapshots.mockResolvedValue({ snapshots: [] });
  api.getAdminWatches.mockResolvedValue({ watches: [] });
  api.getAdminAlerts.mockResolvedValue({ alerts: [] });
  api.getAdminSections.mockResolvedValue({ section_ids: ["1002-1", "1026-1"] });
  api.getAlertDeliveryStatus.mockResolvedValue({ sent: 0, pending: 0 });
  api.getAdminUsers.mockResolvedValue({ users: [] });
  api.planSnapshots.mockResolvedValue({ dates: ["2024-05-14"] });
});

test("analysts can plan snapshot dates but cannot mutate snapshots", async () => {
  render(<AdminPanel role="analyst" />);

  expect(await screen.findByText("Administration")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Refresh amendment dates" })).not.toBeInTheDocument();

  const planButton = await screen.findByRole("button", { name: "Plan dates" });
  await waitFor(() => expect(planButton).toBeEnabled());
  fireEvent.click(planButton);

  await waitFor(() =>
    expect(api.planSnapshots).toHaveBeenCalledWith(
      "1002",
      "2021-01-01",
      "2026-09-01",
      12,
    ),
  );
  expect(await screen.findByText("2024-05-14")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Fetch selected dates/ })).not.toBeInTheDocument();
});

test("admin snapshot controls remain available", async () => {
  render(<AdminPanel role="admin" />);

  expect(await screen.findByRole("button", { name: "Refresh amendment dates" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Rebuild versions" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Users" })).toBeInTheDocument();
});
