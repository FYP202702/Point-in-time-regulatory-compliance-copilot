import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import AnswerCard from "./AnswerCard";

jest.mock("./DiffPanel", () => function MockDiffPanel({ sectionId, onClose }) {
  return (
    <div>
      Diff for {sectionId}
      <button onClick={onClose}>Close</button>
    </div>
  );
});

test("renders answer transparency details and opens the diff", () => {
  const sub = {
    question: "Was this compliant?",
    status: "answered",
    snapshot_date: "2024-03-15",
    section_path: "12 CFR Ch. X Pt. 1026 § 1026.1",
    answer: "The practice was compliant.",
    warnings: ["Verify the facts"],
    citations: [{
      label: "A",
      section_id: "1026-1",
      heading: "Authority",
      valid_from: "2020-01-01",
      valid_to: null,
      quote: "The cited text.",
    }],
  };

  render(<AnswerCard sub={sub} coverage={{ start: "2021-01-01", end: "2026-09-01" }} />);

  expect(screen.getByText("The practice was compliant.")).toBeInTheDocument();
  expect(screen.getByText(/1026-1/)).toBeInTheDocument();
  expect(screen.getByText("Verify the facts")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "What changed?" }));
  expect(screen.getByText("Diff for 1026-1")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByText("Diff for 1026-1")).not.toBeInTheDocument();
});
