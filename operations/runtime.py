"""Load only digest-verified assets from the operator's private v0.7.3 package."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = "b3e0b2b86adc9d793ca0605706c280b07403a410e9c0d93740f1e452e16592d1"
MODULES = ("engine", "io", "adapter", "reader_v060", "engine_v060", "engine_v064",
           "engine_v065", "metric_dictionary", "comparison", "model_usage", "metric_analysis")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def change(source, before, after):
    if source.count(before) != 1:
        raise ValueError("冻结引擎补丁位置不唯一")
    return source.replace(before, after)


class Runtime:
    def __init__(self, package):
        self.package = Path(package)
        manifest = (self.package / "release-manifest.json").read_bytes()
        if digest(manifest) != MANIFEST:
            raise ValueError("运营计算核发布指纹不符")
        self.files = json.loads(manifest)["files"]
        sources = {m: self.asset("src/" + m + ".js") for m in MODULES}
        # The approved exception is narrow. A deferred row with a mapping or review is invalid.
        sources["metric_dictionary"] = change(sources["metric_dictionary"],
            "if(Boolean(name.trim())!==Boolean(id.trim()))",
            "if(status==='暂缓'&&(name||id||q))issue('暂缓必须同时留空标准名称、ID和复核编号');\n  if(Boolean(name.trim())!==Boolean(id.trim()))")
        sources["metric_dictionary"] = change(sources["metric_dictionary"],
            "['待评审','说明字段'].includes(status)", "['待评审','说明字段','暂缓'].includes(status)")
        # Remove deferred source observations before model, metric and report indices are built.
        sources["engine_v060"] = change(sources["engine_v060"],
            "const data=legacyNormalizeInput(raw);", """const data=legacyNormalizeInput(raw);
 const kind=raw.meta.inputFormat==='DAILY_SOURCE_S'?'日报源':'Data Master';
 data.facts=data.facts.filter(f=>!opsDeferred(f,kind));
 """)
        lib = self.asset("src/library.js")
        mappings = lib[lib.index("function mappingTable("):lib.index("const normalizeWithoutLibrary")]
        app = self.asset("src/app.js")
        validator = app[app.index("function validateConfigRows("):app.index("function addManual(")]
        layout = self.asset("src/layout.js")
        layout_contract = layout[:layout.index("function savedReportLayout(")]
        editor = self.asset("src/layout_editor.js")
        verify_layout = editor[editor.index("const signatureWithInputs="):editor.index("function layoutOptions(")]
        rendering = self.asset("src/render.js")
        number_formats = rendering[rendering.index("function dailyRequestScale("):rendering.index("function fittedText(")]
        helpers = (HERE / "kernel.js").read_text(encoding="utf8")
        self.code = "\n".join([*(sources[k] for k in MODULES), mappings, validator, layout_contract, verify_layout, number_formats, helpers])
        self.config = {k: self.asset("config/" + v + ".json") for k, v in (
            ("opsImportRules", "import-ruleset"), ("metricDirectory", "metric-dictionary"),
            ("businessPreset", "business-template"))}
        self.identity = digest(encode([MANIFEST, self.code, self.config]).encode())

    def asset(self, key):
        content = (self.package / key).read_bytes()
        expected = self.files[key]
        if len(content) != expected["bytes"] or digest(content) != expected["sha256"]:
            raise ValueError("冻结引擎资产不匹配")
        return content.decode("utf8")
