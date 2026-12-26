import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import DiffPanel from "./DiffPanel";
import { getDiff } from "./api";

jest.mock("./api");

test("loads and renders an unchanged section diff", async () => {
  getDiff.mockResolvedValue({
    status: "unchanged",
    words_added: 0,
    words_removed: 0,
    ops: [],
    amendments: [],
  });

  render(
    <DiffPanel
      sectionId="1026-1"
      defaultFrom="2024-01-01"
      defaultTo="2026-09-01"
      min="2021-01-01"
      max="2026-09-01"
      onClose={jest.fn()}
    />,
  );

  expect(await screen.findByText(/Status:/)).toHaveTextContent("unchanged");
  expect(screen.getByText("The section text is identical on both dates.")).toBeInTheDocument();
  await waitFor(() =>
    expect(getDiff).toHaveBeenCalledWith("1026-1", "2024-01-01", "2026-09-01"),
  );
});
