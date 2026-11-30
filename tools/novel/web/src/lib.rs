use novel_core::{
    Action, Edit, Format, Frame, Preview, PreviewConfig, Program, Project, analyze,
    apply_graph_checked_edit, json, update_text, validation,
};
use serde::Serialize;
use wasm_bindgen::prelude::*;
use yonaki_novel_format::Yonaki;

fn js_error(error: impl ToString) -> JsError {
    JsError::new(&error.to_string())
}

fn json_string(value: &impl Serialize) -> Result<String, JsError> {
    Ok(String::from_utf8(json(value).map_err(js_error)?).expect("JSON is UTF-8"))
}

#[wasm_bindgen]
#[derive(Default)]
pub struct Editor {
    project: Project,
    program: Option<Program>,
    preview: Option<Preview>,
}

#[wasm_bindgen]
impl Editor {
    #[wasm_bindgen(constructor)]
    pub fn new() -> Self {
        Self::default()
    }

    pub fn config(&self) -> Result<String, JsError> {
        json_string(&(Yonaki.name(), Yonaki.layout(), Yonaki.commands()))
    }

    pub fn accepts(&self, path: &str) -> bool {
        Yonaki.accept_path(path)
    }

    pub fn accepts_artwork(&self, path: &str) -> bool {
        Yonaki::is_artwork_path(path) && self.accepts(path)
    }

    pub fn attachment_path(name: &str, active_script: &str) -> String {
        Yonaki::attachment_path(name, active_script)
    }

    pub fn add_file(&mut self, path: String, data: Vec<u8>) -> Result<(), JsError> {
        if !self.accepts(&path) {
            return Err(js_error(format!("Unsupported project file {path}")));
        }
        if Yonaki::is_text_path(&path) {
            std::str::from_utf8(&data).map_err(|_| js_error(format!("{path} is not UTF-8")))?;
        }
        self.project.insert(path, data).map_err(js_error)?;
        self.invalidate();
        Ok(())
    }

    pub fn merge(&mut self, other: &mut Editor) -> Result<(), JsError> {
        self.project.merge(&mut other.project).map_err(js_error)?;
        self.invalidate();
        other.invalidate();
        Ok(())
    }

    pub fn load_zip(&mut self, data: &[u8]) -> Result<(), JsError> {
        if self.project.paths().next().is_some() {
            return Err(js_error("Open ZIPs in a fresh project"));
        }
        self.project = Project::from_zip(&Yonaki, data).map_err(js_error)?;
        self.invalidate();
        Ok(())
    }

    pub fn new_project(&mut self) -> Result<(), JsError> {
        let (path, source) = Yonaki.new_source();
        self.add_file(path.into(), source.as_bytes().to_vec())
    }

    pub fn text(&self, path: &str) -> Result<String, JsError> {
        self.project.text(path).map(str::to_owned).map_err(js_error)
    }

    pub fn update(&mut self, path: &str, text: &str) -> Result<(), JsError> {
        let original = self.project.text(path).map_err(js_error)?;
        let revised = update_text(original, text);
        if revised != original {
            self.project.replace_text(path, revised).map_err(js_error)?;
            self.invalidate();
        }
        Ok(())
    }

    pub fn edit(&mut self, edit: &str) -> Result<(), JsError> {
        let edit: Edit = serde_json::from_str(edit).map_err(js_error)?;
        apply_graph_checked_edit(&Yonaki, &mut self.project, edit).map_err(js_error)?;
        self.invalidate();
        Ok(())
    }

    pub fn analyze(&mut self) -> Result<String, JsError> {
        let (program, graph) = analyze(&Yonaki, &self.project);
        let report = json_string(&serde_json::json!({
            "files": program.files, "entries": program.entries, "labels": program.labels,
            "assets": program.assets, "diagnostics": program.diagnostics, "graph": graph
        }))?;
        self.program = Some(program);
        Ok(report)
    }

    pub fn validate(&self) -> Result<String, JsError> {
        let (program, _) = analyze(&Yonaki, &self.project);
        json_string(&validation(&Yonaki, &self.project, &program).map_err(js_error)?)
    }

    pub fn rom_endings(&self, first_script: &str) -> Result<Option<Vec<u8>>, JsError> {
        let path = Yonaki::endings_path(&self.project, first_script).map_err(js_error)?;
        Ok(path.and_then(|path| self.file(path)))
    }

    pub fn preview_start(&mut self, config: &str) -> Result<String, JsError> {
        let config: PreviewConfig = serde_json::from_str(config).map_err(js_error)?;
        let program = self
            .program
            .get_or_insert_with(|| Yonaki.parse(&self.project));
        let preview = Preview::new(&Yonaki, program, config).map_err(js_error)?;
        let report = json_string(preview.frame())?;
        self.preview = Some(preview);
        Ok(report)
    }

    pub fn preview_step(&mut self, action: &str) -> Result<String, JsError> {
        let action: Action = serde_json::from_str(action).map_err(js_error)?;
        let program = self
            .program
            .as_ref()
            .ok_or_else(|| js_error("Start the preview first"))?;
        let preview = self
            .preview
            .as_mut()
            .ok_or_else(|| js_error("Start the preview first"))?;
        preview.step(&Yonaki, program, action).map_err(js_error)?;
        json_string(preview.frame())
    }

    pub fn preview_svg(&self) -> Result<String, JsError> {
        let frame: &Frame = self
            .preview
            .as_ref()
            .ok_or_else(|| js_error("Start the preview first"))?
            .frame();
        Ok(novel_core::render_svg(
            &Yonaki.layout(),
            frame,
            &self.project,
        ))
    }

    pub fn file(&self, path: &str) -> Option<Vec<u8>> {
        self.project.bytes(path).map(<[u8]>::to_vec)
    }

    pub fn export_zip(&self) -> Result<Vec<u8>, JsError> {
        self.project.to_zip().map_err(js_error)
    }
}

impl Editor {
    fn invalidate(&mut self) {
        self.program = None;
        self.preview = None;
    }
}
