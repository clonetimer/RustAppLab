use std::ffi::OsString;
use std::path::Path;

fn on_path(name: &str) -> bool {
    std::env::var_os("PATH")
        .map(|path| std::env::split_paths(&path).any(|dir| dir.join(name).is_file()))
        .unwrap_or(false)
}

fn launch_workbench(exe: &Path, args: &[OsString]) -> Result<(), String> {
    let root = exe.parent().ok_or("无法确定 RustAppLab 所在目录")?;
    std::env::set_current_dir(root).map_err(|e| format!("无法打开软件目录：{e}"))?;
    let suffix = std::env::consts::EXE_SUFFIX;
    if on_path(&format!("rustc{suffix}")) && on_path(&format!("cargo{suffix}")) {
        println!("已在 PATH 找到 Rust/Cargo；实际编译时验证工具链与链接器。");
    } else {
        eprintln!("工具链尚未准备：可以先浏览课程；运行和检查代码前请安装 Rust/Cargo（https://rust-lang.org/tools/install/）。");
    }
    if cfg!(windows) {
        println!("编译 Rust 练习需 MSVC C++ 构建工具和 Windows SDK。");
    }
    if args.is_empty() {
        labquest::workbench::run(&[OsString::from("--open")])
    } else {
        labquest::workbench::run(args)
    }
}

// The root EXE is both the double-click entry and the real LabQuest CLI.
// The workbench launches current_exe() with "learn check" from the learner
// directory. Never redirect an explicit CLI command or change its cwd.
fn launcher_arguments(args: &[OsString]) -> bool {
    args.is_empty()
        || matches!(
            args.first().and_then(|arg| arg.to_str()),
            Some("--workspace" | "--port" | "--open" | "--help" | "-h" | "help")
        )
}

fn main() {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let exe = std::env::current_exe().ok();
    let launcher = exe
        .as_deref()
        .and_then(Path::file_stem)
        .and_then(|name| name.to_str())
        .is_some_and(|name| name.eq_ignore_ascii_case("RustAppLab"));
    let launch = launcher && launcher_arguments(&args);
    let result = if let Some(path) = exe.as_deref().filter(|_| launch) {
        launch_workbench(path, &args)
    } else {
        labquest::run(&args)
    };
    if let Err(err) = result {
        eprintln!("LabQuest 错误：{err}");
        if launcher && args.is_empty() {
            eprintln!("按 Enter 关闭窗口。");
            let _ = std::io::stdin().read_line(&mut String::new());
        } else {
            eprintln!("运行 `cargo run -p labquest -- help` 查看帮助。");
        }
        std::process::exit(2);
    }
}

#[cfg(test)]
mod tests {
    use super::launcher_arguments;
    use std::ffi::OsString;

    #[test]
    fn only_default_and_bare_workbench_options_launch_browser_mode() {
        assert!(launcher_arguments(&[]));
        for flag in ["--workspace", "--port", "--open", "--help", "-h", "help"] {
            assert!(launcher_arguments(&[OsString::from(flag)]));
        }
        for command in ["learn", "beginner", "studio", "app", "--version"] {
            assert!(!launcher_arguments(&[OsString::from(command)]));
        }
        assert!(!launcher_arguments(&["workbench".into()]));
        assert!(!launcher_arguments(&["version".into()]));
        assert!(!launcher_arguments(&[
            "learn".into(),
            "check".into(),
            "我的 学员".into(),
            "1".into(),
        ]));
    }
}
