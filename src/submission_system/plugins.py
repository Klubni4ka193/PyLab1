"""Trusted analyzer plugins. Submission code is never executed."""
from importlib.metadata import entry_points
from submission_system.analyzer_service import AnalyzerRegistry
from submission_system.analyzers import LengthAnalyzer, TemplateAnalyzer
from submission_system.models import AnalysisReport, Submission
from submission_system.analyzers import AnalyzerContext


class PermanentError(Exception):
    pass


class TransientError(Exception):
    pass


class AIDeclarationAnalyzer:
    analyzer_id = "ai-declaration"
    analyzer_version = "1.0"

    def analyze(self, submission: Submission, context: AnalyzerContext) -> AnalysisReport:
        valid = not submission.ai_declaration.used or bool(submission.ai_declaration.details.strip())
        return AnalysisReport(self.analyzer_id, self.analyzer_version,
                              ["AI-декларация заполнена." if valid else "Уточните использование ИИ."], evidence=[])


class BrokenAnalyzer:
    analyzer_id = "broken"
    analyzer_version = "1.0"

    def analyze(self, submission: Submission, context: AnalyzerContext) -> AnalysisReport:
        raise PermanentError("demonstration plugin failure")


class TokenSimilarityAnalyzer:
    analyzer_id = "token-similarity"
    analyzer_version = "2.0"
    method = "token"

    def analyze(self, submission: Submission, context: AnalyzerContext) -> AnalysisReport:
        from submission_system.features import extract
        from submission_system.comparison import compare
        reference = getattr(context,"reference_submission",None)
        if reference is None:
            return AnalysisReport(self.analyzer_id,self.analyzer_version,
                ["insufficient_evidence: эталонная сдача для сравнения не задана."],evidence=[])
        pair = compare(extract(submission,context.allowed_templates),extract(reference,context.allowed_templates),self.method)
        evidence = [{"field":"code","line":e["left_lines"][0],"end_line":e["left_lines"][1],
                     "reference_submission_id":reference.submission_id,"reference_lines":e["right_lines"]}
                    for e in pair["evidence"]]
        return AnalysisReport(self.analyzer_id,self.analyzer_version,
            [pair["explanation"],f"Статус: {pair['status']}; config_hash={pair['config_hash']}"],
            similarity=pair["score"],evidence=evidence)


class ASTSimilarityAnalyzer(TokenSimilarityAnalyzer):
    analyzer_id = "ast-similarity"
    method = "ast"


def registry() -> AnalyzerRegistry:
    result = AnalyzerRegistry()
    for analyzer in (LengthAnalyzer, TemplateAnalyzer, AIDeclarationAnalyzer, BrokenAnalyzer, TokenSimilarityAnalyzer, ASTSimilarityAnalyzer):
        result.register(analyzer.analyzer_id, analyzer)
    for plugin in entry_points(group="submission_system.analyzers"):
        result.register(plugin.name, plugin.load())
    return result
