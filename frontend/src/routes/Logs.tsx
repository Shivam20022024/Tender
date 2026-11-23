import { Play } from "lucide-react";
import { PageHeader } from "../components/Feedback";
import { LogPanel } from "../components/LogPanel";
import { RunPipelineButton } from "../components/RunPipelineButton";

export default function Logs() {
  return (
    <>
      <PageHeader
        title="Crawler controls & logs"
        subtitle="Start a run and follow its output from dashboard_logs/"
        actions={
          <>
            <RunPipelineButton label="Run crawler, PDFs + matching now" leading={Play} />
          </>
        }
      />
      <div className="grid gap-5 xl:grid-cols-2">
        <LogPanel name="crawler" title="Crawler log" job="crawler" />
        <LogPanel name="pdf_scraper" title="PDF scraper log" job="pdf" />
        <LogPanel name="scheduler" title="Scheduler log" />
        <LogPanel name="eligibility_matcher" title="Eligibility matcher log" job="matcher" />
      </div>
    </>
  );
}
