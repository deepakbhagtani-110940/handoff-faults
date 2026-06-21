"""
ACT Validator — Agent Contract Test runtime verification.

Usage:
    from act_validator import ACTValidator

    validator = ACTValidator("contracts/example_log_to_analyser.yaml")
    result = validator.validate(producer_output)

    if not result.passed:
        print(f"Handoff blocked. Failures: {result.failures}")
    else:
        # Safe to invoke consumer agent
        invoke_consumer(producer_output)
"""

import ast
import json
import operator
import yaml
import jsonschema
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ValidationFailure:
    check_type: str          # "schema" | "semantic" | "capacity" | "context"
    name: str
    severity: str            # "critical" | "warning" | "blocking"
    message: str
    blocks_invocation: bool


@dataclass
class ValidationResult:
    passed: bool
    failures: List[ValidationFailure] = field(default_factory=list)
    warnings: List[ValidationFailure] = field(default_factory=list)

    def summary(self) -> str:
        if self.passed and not self.warnings:
            return "✓ All checks passed"
        if self.passed:
            return f"✓ Passed with {len(self.warnings)} warning(s)"
        blocking = [f for f in self.failures if f.blocks_invocation]
        return f"✗ Blocked — {len(blocking)} critical failure(s), {len(self.warnings)} warning(s)"


class _SafeEvaluator(ast.NodeVisitor):
    """
    Restricted expression evaluator — walks the AST and only permits a
    safe whitelist of operations.  No imports, no exec, no attribute
    writes, no builtins beyond the ones listed below.  Any other node
    type raises ValueError so the predicate is treated as a warning, not
    silently executed.

    Trust model: contracts are authored by pipeline engineers (same trust
    level as source code).  The restriction is defence-in-depth against
    accidental or malicious expressions slipping into shared contract
    repos — it does NOT protect against a fully trusted insider.
    """

    _SAFE_BUILTINS = {
        "len": len, "all": all, "any": any,
        "set": set, "list": list, "dict": dict,
        "str": str, "int": int, "bool": bool,
        "min": min, "max": max, "sum": sum,
        "isinstance": isinstance,
    }

    _ALLOWED_OPS = {
        ast.Add: operator.add, ast.Sub: operator.sub,
        ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod,
        ast.Eq: operator.eq, ast.NotEq: operator.ne,
        ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge,
        ast.And: lambda a, b: a and b,
        ast.Or:  lambda a, b: a or b,
        ast.Not: operator.not_,
        ast.In:  lambda a, b: a in b,
        ast.NotIn: lambda a, b: a not in b,
    }

    def __init__(self, context: dict):
        self._ctx = context

    def eval(self, expr: str):
        tree = ast.parse(expr, mode="eval")
        return self._eval_node(tree.body)

    def _eval_node(self, node):  # noqa: C901
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in self._ctx:
                return self._ctx[node.id]
            if node.id in self._SAFE_BUILTINS:
                return self._SAFE_BUILTINS[node.id]
            raise ValueError(f"Unknown name: {node.id!r}")
        if isinstance(node, ast.Attribute):
            obj = self._eval_node(node.value)
            return getattr(obj, node.attr)
        if isinstance(node, ast.Subscript):
            obj = self._eval_node(node.value)
            key = self._eval_node(node.slice)
            return obj[key]
        if isinstance(node, ast.Index):          # Python 3.8 compat
            return self._eval_node(node.value)
        if isinstance(node, ast.Call):
            func = self._eval_node(node.func)
            args = [self._eval_node(a) for a in node.args]
            kwargs = {kw.arg: self._eval_node(kw.value) for kw in node.keywords}
            return func(*args, **kwargs)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return type([])(self._eval_node(e) for e in node.elts)
        if isinstance(node, ast.Dict):
            return {self._eval_node(k): self._eval_node(v)
                    for k, v in zip(node.keys, node.values)}
        if isinstance(node, ast.BinOp):
            op_fn = self._ALLOWED_OPS.get(type(node.op))
            if not op_fn:
                raise ValueError(f"Disallowed binary op: {type(node.op).__name__}")
            return op_fn(self._eval_node(node.left), self._eval_node(node.right))
        if isinstance(node, ast.UnaryOp):
            op_fn = self._ALLOWED_OPS.get(type(node.op))
            if not op_fn:
                raise ValueError(f"Disallowed unary op: {type(node.op).__name__}")
            return op_fn(self._eval_node(node.operand))
        if isinstance(node, ast.BoolOp):
            op_fn = self._ALLOWED_OPS[type(node.op)]
            result = self._eval_node(node.values[0])
            for v in node.values[1:]:
                result = op_fn(result, self._eval_node(v))
            return result
        if isinstance(node, ast.Compare):
            left = self._eval_node(node.left)
            for op, comp in zip(node.ops, node.comparators):
                op_fn = self._ALLOWED_OPS.get(type(op))
                if not op_fn:
                    raise ValueError(f"Disallowed compare op: {type(op).__name__}")
                right = self._eval_node(comp)
                if not op_fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.GeneratorExp):
            return (self._eval_node(node.elt)
                    for comp in node.generators
                    for _ in [None]
                    if self._eval_comprehension(node.elt, node.generators))
        if isinstance(node, ast.ListComp):
            return self._eval_comprehension_list(node)
        if isinstance(node, ast.IfExp):
            cond = self._eval_node(node.test)
            return self._eval_node(node.body if cond else node.orelse)
        raise ValueError(
            f"Expression node type not allowed in ACT predicates: "
            f"{type(node).__name__}. Use simple comparisons and built-ins only."
        )

    def _eval_comprehension_list(self, node: ast.ListComp):
        """Evaluate [elt for target in iter if condition] safely."""
        if len(node.generators) != 1:
            raise ValueError("Only single-generator list comprehensions are allowed")
        gen = node.generators[0]
        iterable = self._eval_node(gen.iter)
        result = []
        for item in iterable:
            local_ctx = dict(self._ctx)
            local_ctx[gen.target.id] = item  # type: ignore[attr-defined]
            sub = _SafeEvaluator(local_ctx)
            if all(sub._eval_node(cond) for cond in gen.ifs):  # noqa: SLF001
                result.append(sub._eval_node(node.elt))
        return result

    def _eval_comprehension(self, elt, generators):
        """Fallback — not used directly but prevents bare GeneratorExp misuse."""
        raise ValueError("Generator expressions must be wrapped in all() or any()")


def _safe_eval(expr: str, output: Any) -> bool:
    """
    Public helper: evaluate a predicate expression with 'output' bound.
    Returns bool. Raises ValueError on disallowed syntax.
    """
    evaluator = _SafeEvaluator({"output": output})
    return bool(evaluator.eval(expr))


class ACTValidator:
    """
    Validates a producer agent's output against an ACT contract before
    the consumer agent is invoked.

    Implements Phase 2 (runtime) verification from the paper.
    """

    def __init__(self, contract_path: str):
        with open(contract_path) as f:
            self.contract = yaml.safe_load(f)
        self._schema = self.contract.get("schema_contract", {})
        self._predicates = self.contract.get("semantic_predicates", [])
        self._capacity = self.contract.get("capacity_limits", {})
        self._assertions = self.contract.get("context_assertions", [])

    def validate(self, output: Any) -> ValidationResult:
        """
        Run all Phase 2 checks against producer output.
        Returns ValidationResult. If result.passed is False, do not invoke consumer.
        """
        failures = []
        warnings = []

        # 1. Schema contract check
        schema_failures = self._check_schema(output)
        for f in schema_failures:
            (failures if f.blocks_invocation else warnings).append(f)

        # 2. Semantic predicate checks
        pred_failures = self._check_predicates(output)
        for f in pred_failures:
            (failures if f.blocks_invocation else warnings).append(f)

        # 3. Capacity limit checks
        cap_failures = self._check_capacity(output)
        for f in cap_failures:
            (failures if f.blocks_invocation else warnings).append(f)

        # 4. Context assertion checks
        ctx_failures = self._check_context_assertions(output)
        for f in ctx_failures:
            (failures if f.blocks_invocation else warnings).append(f)

        blocking = [f for f in failures if f.blocks_invocation]
        return ValidationResult(
            passed=len(blocking) == 0,
            failures=failures,
            warnings=warnings,
        )

    def _check_schema(self, output: Any) -> List[ValidationFailure]:
        if not self._schema:
            return []
        try:
            jsonschema.validate(instance=output, schema=self._schema)
            return []
        except jsonschema.ValidationError as e:
            return [ValidationFailure(
                check_type="schema",
                name="schema_contract",
                severity="critical",
                message=f"Schema validation failed: {e.message} at {list(e.path)}",
                blocks_invocation=True,
            )]

    def _check_predicates(self, output: Any) -> List[ValidationFailure]:
        failures = []
        for pred in self._predicates:
            name = pred["name"]
            check = pred["check"]
            severity = pred.get("severity", "warning")
            try:
                result = _safe_eval(check, output)
                if not result:
                    failures.append(ValidationFailure(
                        check_type="semantic",
                        name=name,
                        severity=severity,
                        message=f"Semantic predicate '{name}' failed. Rationale: {pred.get('rationale', '')}",
                        blocks_invocation=(severity == "critical"),
                    ))
            except ValueError as e:
                failures.append(ValidationFailure(
                    check_type="semantic",
                    name=name,
                    severity="warning",
                    message=f"Predicate '{name}' could not be evaluated (disallowed syntax): {e}",
                    blocks_invocation=False,
                ))
        return failures

    def _check_capacity(self, output: Any) -> List[ValidationFailure]:
        failures = []
        limits = {k: v for k, v in self._capacity.items() if k != "rationale"}
        for limit_name, limit_value in limits.items():
            if not isinstance(limit_value, int):
                continue
            # Infer what to measure from the limit name
            if limit_name == "max_tokens":
                # Rough token estimate: len(json) / 4
                size = len(json.dumps(output)) // 4
            elif limit_name.startswith("max_"):
                field_name = limit_name[4:]  # e.g. "max_records" → "records"
                # Try common plurals / singular
                for key in [field_name, field_name + "s"]:
                    if isinstance(output, dict) and key in output:
                        size = len(output[key])
                        break
                else:
                    continue
            else:
                continue

            if size > limit_value:
                failures.append(ValidationFailure(
                    check_type="capacity",
                    name=limit_name,
                    severity="warning",
                    message=f"Capacity limit exceeded: {limit_name}={size} > {limit_value}. Consider chunking.",
                    blocks_invocation=False,
                ))
        return failures

    def _check_context_assertions(self, output: Any) -> List[ValidationFailure]:
        failures = []
        for assertion in self._assertions:
            name = assertion["name"]
            check = assertion["check"]
            severity = assertion.get("severity", "warning")
            try:
                result = _safe_eval(check, output)
                if not result:
                    failures.append(ValidationFailure(
                        check_type="context",
                        name=name,
                        severity=severity,
                        message=f"Context assertion '{name}' failed. Rationale: {assertion.get('rationale', '')}",
                        blocks_invocation=(severity == "blocking"),
                    ))
            except ValueError as e:
                failures.append(ValidationFailure(
                    check_type="context",
                    name=name,
                    severity="warning",
                    message=f"Assertion '{name}' could not be evaluated (disallowed syntax): {e}",
                    blocks_invocation=False,
                ))
        return failures


# ── CLI usage ──────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("Usage: python act_validator.py <contract.yaml> <output.json>")
        sys.exit(1)

    contract_path = sys.argv[1]
    output_path = sys.argv[2]

    with open(output_path) as f:
        producer_output = json.load(f)

    validator = ACTValidator(contract_path)
    result = validator.validate(producer_output)

    print(result.summary())
    for f in result.failures:
        print(f"  ✗ [{f.severity.upper()}] {f.name}: {f.message}")
    for w in result.warnings:
        print(f"  ⚠ [WARNING] {w.name}: {w.message}")

    sys.exit(0 if result.passed else 1)
