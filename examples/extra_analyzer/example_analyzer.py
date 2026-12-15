"""A separately installable trusted plugin; API v1."""
from submission_system.analyzers import AnalyzerContext
from submission_system.models import AnalysisReport,Submission


class NonemptyAnalyzer:
    analyzer_id = "nonempty"
    analyzer_version = "1.0"

    def analyze(self, submission: Submission, context: AnalyzerContext) -> AnalysisReport:
        present=bool(submission.text.strip() or submission.code.strip())
        return AnalysisReport(self.analyzer_id,self.analyzer_version,
            ["Есть содержимое." if present else "insufficient_evidence: пустая сдача."],evidence=[])
