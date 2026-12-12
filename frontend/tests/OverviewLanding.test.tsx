import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { OverviewLanding } from "@/components/OverviewLanding";

describe("OverviewLanding", () => {
  it("renders Windows .exe, macOS/Linux .zip, SmartScreen/SHA256 notes, and hardware table", () => {
    render(
      <OverviewLanding
        isConnected={false}
        isConnectingWorker={false}
        initialCloudUrl=""
        initialCloudToken=""
        errorMessage={null}
        onEnterWorkspace={vi.fn()}
        onQuickConnectWorker={vi.fn()}
      />
    );

    expect(screen.getByRole("link", { name: /Download Windows Installer/i })).toHaveAttribute(
      "href",
      expect.stringContaining("ViceClip-Studio-Setup.exe")
    );
    expect(screen.getByRole("link", { name: /macOS \/ Linux \(\.zip\)/i })).toHaveAttribute(
      "href",
      expect.stringContaining("ViceClip-Studio-Portable.zip")
    );
    expect(screen.getByText(/More info -> Run anyway/i)).toBeInTheDocument();
    expect(screen.getByText(/Get-FileHash/i)).toBeInTheDocument();
    expect(screen.getByText(/NVIDIA RTX 3050/i)).toBeInTheDocument();
  });

  it("invokes onEnterWorkspace when Open Studio Workspace is clicked", () => {
    const onEnterWorkspace = vi.fn();
    render(
      <OverviewLanding
        isConnected={false}
        isConnectingWorker={false}
        initialCloudUrl=""
        initialCloudToken=""
        errorMessage={null}
        onEnterWorkspace={onEnterWorkspace}
        onQuickConnectWorker={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /Open Studio Workspace/i }));
    expect(onEnterWorkspace).toHaveBeenCalledTimes(1);
  });
});
