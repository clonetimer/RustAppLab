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

fn main() {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let exe = std::env::current_exe().ok();
    let launcher = exe
        .as_deref()
        .and_then(Path::file_stem)
        .and_then(|name| name.to_str())
        .is_some_and(|name| name.eq_ignore_ascii_case("RustAppLab"));
    let result = if let Some(path) = exe.as_deref().filter(|_| launcher) {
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
