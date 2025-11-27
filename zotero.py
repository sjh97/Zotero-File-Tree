import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext # scrolledtext 추가
import sqlite3
import os
import shutil
import stat
from pathlib import Path

# --- 핵심 로직 (기존 코드 재활용) ---

def remove_readonly(func, path, excinfo):
    """읽기 전용 속성 강제 해제 후 삭제"""
    os.chmod(path, stat.S_IWRITE)
    func(path)

def get_collection_paths(cursor):
    """컬렉션 트리 구조 파싱"""
    cursor.execute("SELECT collectionID, collectionName, parentCollectionID FROM collections")
    rows = cursor.fetchall()
    
    id_map = {row[0]: {'name': row[1], 'parent': row[2]} for row in rows}
    path_map = {}

    def build_path(col_id):
        if col_id not in id_map: return ""
        if col_id in path_map: return path_map[col_id]
        
        current = id_map[col_id]
        parent_id = current['parent']
        
        if parent_id:
            full_path = os.path.join(build_path(parent_id), current['name'])
        else:
            full_path = current['name']
            
        path_map[col_id] = full_path
        return full_path

    for col_id in id_map:
        build_path(col_id)
        
    return path_map

def run_linker_process(db_path_str, src_dir_str, out_dir_str, status_label, log_widget):
    """실제 작업을 수행하는 함수"""
    db_path = Path(db_path_str)
    src_dir = Path(src_dir_str)
    out_dir = Path(out_dir_str)

    # 로그 출력용 헬퍼 함수
    def log(message):
        log_widget.insert(tk.END, message + "\n")
        log_widget.see(tk.END) # 스크롤을 항상 맨 아래로
        log_widget.update()    # 화면 갱신

    # 1. 유효성 검사
    if not db_path.exists():
        messagebox.showerror("에러", "Zotero DB 파일을 찾을 수 없습니다.")
        return
    if not src_dir.exists():
        messagebox.showerror("에러", "PDF 원본 폴더를 찾을 수 없습니다.")
        return

    log("--- 작업 시작 ---")

    # 2. 출력 폴더 초기화
    status_label.config(text="상태: 기존 폴더 정리 중...")
    log("기존 폴더 정리 중...")
    
    if out_dir.exists():
        try:
            shutil.rmtree(out_dir, onerror=remove_readonly)
        except Exception as e:
            msg = f"기존 폴더 삭제 중 오류 발생 (진행은 계속됩니다): {e}"
            log(f"[Warning] {msg}")
            pass
            
    if not out_dir.exists():
        out_dir.mkdir(parents=True)

    # 3. DB 연결 및 작업
    conn = None
    try:
        status_label.config(text="상태: DB 분석 중...")
        log("DB 읽는 중...")
        
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        col_paths = get_collection_paths(cursor)
        
        query = """
        SELECT c.collectionID, ia.path
        FROM collectionItems ci
        JOIN items i ON ci.itemID = i.itemID
        JOIN itemAttachments ia ON ia.parentItemID = i.itemID
        JOIN collections c ON ci.collectionID = c.collectionID
        WHERE ia.path IS NOT NULL
        """
        cursor.execute(query)
        results = cursor.fetchall()
        
        total_files = len(results)
        status_label.config(text=f"상태: {total_files}개 파일 연결 생성 중...")
        log(f"총 {total_files}개의 연결 작업을 시작합니다.")

        success_count = 0
        skip_count = 0
        
        for col_id, file_path_raw in results:
            if col_id not in col_paths: continue
            
            filename = os.path.basename(file_path_raw)
            # 접두어 제거
            if filename.startswith('attachments:'): filename = filename.replace('attachments:', '')
            if filename.startswith('storage:'): filename = filename.replace('storage:', '')
                
            real_file_path = src_dir / filename
            
            # [요청하신 부분] 원본 파일이 없으면 로그 창에 출력
            if not real_file_path.exists():
                log(f"[누락됨] 원본 없음: {filename}")
                skip_count += 1
                continue

            target_folder = out_dir / col_paths[col_id]
            target_link = target_folder / filename

            target_folder.mkdir(parents=True, exist_ok=True)

            try:
                if target_link.exists():
                    try:
                        os.unlink(target_link)
                    except:
                        pass
                
                # 하드 링크 생성
                os.link(real_file_path, target_link)
                success_count += 1
            except OSError as e:
                log(f"[에러] 링크 생성 실패: {filename} ({e})")
        
        status_label.config(text="상태: 완료")
        log("-" * 30)
        log(f"작업 완료!")
        log(f"성공: {success_count}개")
        log(f"실패(누락): {skip_count}개")
        messagebox.showinfo("성공", f"작업이 완료되었습니다!\n성공: {success_count}\n누락: {skip_count}")

    except Exception as e:
        status_label.config(text="상태: 오류 발생")
        log(f"[치명적 오류] {str(e)}")
        log(f"[치명적 오류] Zotero가 실행 중인지 확인하세요. (실행 중이면 종료 후 다시 시도하세요.)")
        messagebox.showerror("치명적 오류", str(e))
    finally:
        if conn: conn.close()

# --- GUI 설정 ---

def select_file(entry_widget):
    filename = filedialog.askopenfilename(filetypes=[("SQLite DB", "*.sqlite"), ("All Files", "*.*")])
    if filename:
        entry_widget.delete(0, tk.END)
        entry_widget.insert(0, filename)

def select_folder(entry_widget):
    foldername = filedialog.askdirectory()
    if foldername:
        entry_widget.delete(0, tk.END)
        entry_widget.insert(0, foldername)

def start_gui():
    root = tk.Tk()
    root.title("Zotero Folder Linker")
    root.geometry("600x500") # 창 크기를 늘렸습니다 (로그 창 공간 확보)
    root.resizable(True, True)

    # 기본값 설정
    default_db = r"C:\Users\OWNER\Zotero\zotero.sqlite"
    default_src = r"C:\Users\OWNER\OneDrive\zotero_pdfs"
    default_out = r"C:\Users\OWNER\OneDrive\zotero_library_tree"

    # 1. DB 파일 선택
    tk.Label(root, text="Zotero DB 파일 (zotero.sqlite):").pack(anchor="w", padx=10, pady=(10, 0))
    frame_db = tk.Frame(root)
    frame_db.pack(fill="x", padx=10, pady=2)
    entry_db = tk.Entry(frame_db)
    entry_db.insert(0, default_db)
    entry_db.pack(side="left", fill="x", expand=True)
    tk.Button(frame_db, text="찾기", command=lambda: select_file(entry_db)).pack(side="right", padx=(5, 0))

    # 2. 원본 PDF 폴더
    tk.Label(root, text="원본 PDF 폴더 (zotero_pdfs):").pack(anchor="w", padx=10, pady=(10, 0))
    frame_src = tk.Frame(root)
    frame_src.pack(fill="x", padx=10, pady=2)
    entry_src = tk.Entry(frame_src)
    entry_src.insert(0, default_src)
    entry_src.pack(side="left", fill="x", expand=True)
    tk.Button(frame_src, text="찾기", command=lambda: select_folder(entry_src)).pack(side="right", padx=(5, 0))

    # 3. 목표 폴더
    tk.Label(root, text="생성할 목표 폴더:").pack(anchor="w", padx=10, pady=(10, 0))
    frame_out = tk.Frame(root)
    frame_out.pack(fill="x", padx=10, pady=2)
    entry_out = tk.Entry(frame_out)
    entry_out.insert(0, default_out)
    entry_out.pack(side="left", fill="x", expand=True)
    tk.Button(frame_out, text="찾기", command=lambda: select_folder(entry_out)).pack(side="right", padx=(5, 0))

    # 4. 상태 라벨 및 실행 버튼
    status_label = tk.Label(root, text="상태: 대기 중", fg="blue")
    status_label.pack(pady=(10, 5))

    btn_run = tk.Button(root, text="폴더 트리 생성 시작", bg="#DDDDDD", font=("Arial", 11, "bold"), height=2,
                        command=lambda: run_linker_process(entry_db.get(), entry_src.get(), entry_out.get(), status_label, log_text))
    btn_run.pack(fill="x", padx=20, pady=5)

    # 5. [추가됨] 로그 출력 창
    tk.Label(root, text="상세 로그:").pack(anchor="w", padx=10, pady=(10, 0))
    log_text = scrolledtext.ScrolledText(root, height=10, state='normal')
    log_text.pack(fill="both", expand=True, padx=10, pady=5)

    root.mainloop()

if __name__ == "__main__":
    start_gui()