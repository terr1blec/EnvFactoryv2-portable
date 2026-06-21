import json
import os
import time
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

# ---------- Configuration ----------
LOG_FILE_EXTENSION = ".json"
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))

# ---------- Log Directory Management ----------
def get_available_log_directories():
    """Scan current workspace for directories starting with 'log'."""
    log_dirs = []
    
    try:
        for item in os.listdir(_BASE_DIR):
            item_path = os.path.join(_BASE_DIR, item)
            if os.path.isdir(item_path) and item.startswith('log'):
                log_dirs.append(item)
    except (OSError, FileNotFoundError) as e:
        print(f"Error scanning for log directories: {e}")
    
    return sorted(log_dirs)

def get_selected_log_folders(selected_dirs):
    """Get list of absolute paths for selected log directories."""
    folders = []
    
    if selected_dirs is None or 'All' in selected_dirs:
        available_dirs = get_available_log_directories()
        for dir_name in available_dirs:
            folder_path = os.path.join(_BASE_DIR, dir_name)
            if os.path.isdir(folder_path):
                folders.append(os.path.abspath(folder_path))
    else:
        for dir_name in selected_dirs:
            folder_path = os.path.join(_BASE_DIR, dir_name)
            if os.path.isdir(folder_path):
                folders.append(os.path.abspath(folder_path))
    
    return folders

# ---------- Caching for performance ----------
_scan_cache = None
_scan_cache_time = 0
_SCAN_CACHE_TTL_SECONDS = 10

_log_cache = {}
_MAX_LOG_CACHE_SIZE = 500
_CACHE_TTL_SECONDS = 30


def _evict_cache_if_needed():
    """Prevent unbounded cache growth."""
    global _log_cache
    if len(_log_cache) > _MAX_LOG_CACHE_SIZE:
        sorted_items = sorted(_log_cache.items(), 
                            key=lambda x: x[1].get('_cache_time', 0))
        keep_count = int(_MAX_LOG_CACHE_SIZE * 0.8)
        _log_cache = dict(sorted_items[-keep_count:])


def scan_log_folders(force_refresh=False, selected_dirs=None):
    """Scan log folders for JSON files and return sorted list of file paths.
    
    Args:
        force_refresh: If True, ignore cache and reload from file
        selected_dirs: List of selected log directory names (None for all)
    """
    global _scan_cache, _scan_cache_time
    
    current_time = time.time()
    
    # Create cache key based on selected directories
    if selected_dirs is None:
        cache_key = 'all'
    else:
        cache_key = tuple(sorted(selected_dirs))
    
    if not force_refresh and _scan_cache is not None and _scan_cache.get('_key') == cache_key:
        if current_time - _scan_cache_time < _SCAN_CACHE_TTL_SECONDS:
            # Check if any folder has been modified
            try:
                latest_mtime = 0
                for folder in get_selected_log_folders(selected_dirs):
                    if os.path.isdir(folder):
                        folder_mtime = os.path.getmtime(folder)
                        latest_mtime = max(latest_mtime, folder_mtime)
                
                if latest_mtime <= _scan_cache_time:
                    return _scan_cache['files']
            except (OSError, FileNotFoundError):
                pass
    
    log_folders = get_selected_log_folders(selected_dirs)
    json_files = []
    
    for folder in log_folders:
        if not os.path.isdir(folder):
            continue
            
        # Recursively scan for JSON files
        for root, dirs, files in os.walk(folder):
            for file in files:
                if file.endswith(LOG_FILE_EXTENSION):
                    file_path = os.path.join(root, file)
                    json_files.append(file_path)
    
    # Sort by modification time (newest first)
    json_files.sort(key=lambda x: os.path.getmtime(x), reverse=True)
    
    # Update cache
    _scan_cache = {'_key': cache_key, 'files': json_files}
    _scan_cache_time = current_time
    
    return json_files


def get_run_indices(force_refresh=False, max_runs=None, selected_dirs=None):
    """Return list of run indices with their IDs.
    
    Args:
        force_refresh: If True, ignore cache and reload from file
        max_runs: Maximum number of runs to return (None for all)
        selected_dirs: List of selected log directory names (None for all)
    """
    indices = []
    try:
        json_files = scan_log_folders(force_refresh=force_refresh, selected_dirs=selected_dirs)
        
        for file_idx, file_path in enumerate(json_files, 1):
            try:
                # Use filename without extension as run ID
                filename = os.path.basename(file_path)
                run_id = os.path.splitext(filename)[0]
                
                indices.append({
                    'id': run_id,
                    'file_path': file_path,
                    'file_idx': file_idx
                })
                
                if max_runs and len(indices) >= max_runs:
                    break
                    
            except Exception as e:
                print(f"Error processing file {file_path}: {e}")
                indices.append({
                    'id': f"run_{file_idx}",
                    'file_path': file_path,
                    'file_idx': file_idx
                })
                continue
    
    except Exception as e:
        print(f"Error scanning log folders: {e}")
        return []
    
    return indices


def parse_log_data(log_data, file_idx=None, file_path=None):
    """Parse log data from JSON and return structured data.
    
    GenLogger structure: {sub_id: [{agent, system, user, assistant_think, assistant}, ...]}
    """
    try:
        # Use filename without extension as run ID
        if file_path:
            filename = os.path.basename(file_path)
            run_id = os.path.splitext(filename)[0]
        else:
            run_id = f"run_{file_idx}"
        
        sub_ids = {}
        agent_names = set()
        
        # Parse the log structure
        if isinstance(log_data, dict):
            for sub_id, entries in log_data.items():
                if not isinstance(entries, list):
                    continue
                
                items = []
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    
                    agent = entry.get('agent', 'Unknown')
                    agent_names.add(agent)
                    
                    item_data = {
                        'agent': agent,
                        'system': entry.get('system', ''),
                        'user': entry.get('user', ''),
                        'assistant_think': entry.get('assistant_think', ''),
                        'assistant': entry.get('assistant', ''),
                        'sub_id': sub_id,
                        'file_idx': file_idx,
                        'file_path': file_path,
                        'run_id': run_id
                    }
                    items.append(item_data)
                
                if items:
                    sub_ids[sub_id] = items
        
        return {
            'run_id': run_id,
            'sub_ids': sub_ids,
            'agent_names': sorted(list(agent_names)),
            'sub_id_keys': sorted(list(sub_ids.keys())),
            '_cache_time': time.time()
        }
    except Exception as e:
        print(f"Error parsing log data from {file_path}: {e}")
        return {
            'run_id': run_id if file_path else f"run_{file_idx}",
            'sub_ids': {},
            'agent_names': [],
            'sub_id_keys': [],
            '_cache_time': time.time()
        }


def load_log_by_file(file_path, file_idx=None, use_cache=True):
    """Load and parse a specific log from a JSON file."""
    global _log_cache
    
    cache_key = file_path
    
    if use_cache and cache_key in _log_cache:
        return _log_cache[cache_key]
    
    if not os.path.isfile(file_path):
        return None
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            log_data = json.load(f)
        
        parsed_data = parse_log_data(log_data, file_idx, file_path)
        
        if use_cache:
            _evict_cache_if_needed()
            _log_cache[cache_key] = parsed_data
            
        return parsed_data
    except (json.JSONDecodeError, Exception) as e:
        print(f"Error reading file {file_path}: {e}")
        return None


def filter_logs(runs, selected_run, selected_sub_id, selected_agent):
    """Filter logs based on selected criteria"""
    result = {}
    
    # Filter by run
    run_filtered = {}
    if selected_run != 'All':
        if selected_run in runs:
            run_filtered[selected_run] = runs[selected_run]
    else:
        run_filtered = runs.copy()
    
    # Filter by sub_id and agent
    for run_id, run_data in run_filtered.items():
        filtered_sub_ids = {}
        
        for sub_id, items in run_data.get('sub_ids', {}).items():
            # Filter by sub_id
            if selected_sub_id != 'All' and sub_id != selected_sub_id:
                continue
            
            # Filter by agent
            filtered_items = []
            for item in items:
                if selected_agent != 'All' and item['agent'] != selected_agent:
                    continue
                filtered_items.append(item)
            
            if filtered_items:
                filtered_sub_ids[sub_id] = filtered_items
        
        if filtered_sub_ids:
            result[run_id] = {
                'run_id': run_id,
                'sub_ids': filtered_sub_ids,
                'agent_names': run_data.get('agent_names', []),
                'sub_id_keys': run_data.get('sub_id_keys', [])
            }
    
    return result


# ---------- Routes ----------
@app.route('/')
def index():
    """Main page with filters for trace mode."""
    selected_run = request.args.get('run', 'All')
    selected_sub_id = request.args.get('sub_id', 'All')
    selected_agent = request.args.get('agent', 'All')
    selected_log_dirs = request.args.getlist('log_dirs')
    force_refresh = request.args.get('force_refresh', 'false').lower() == 'true'
    max_runs = request.args.get('max_runs', 100, type=int)
    
    # Get available log directories for the filter
    available_log_dirs = get_available_log_directories()
    
    # Handle log directory selection
    if selected_log_dirs and 'All' in selected_log_dirs:
        dirs_for_filter = None
    elif selected_log_dirs:
        dirs_for_filter = selected_log_dirs
    else:
        dirs_for_filter = []
    
    # Get run indices
    indices = get_run_indices(force_refresh=force_refresh, max_runs=max_runs, selected_dirs=dirs_for_filter)
    
    run_ids = [idx['id'] for idx in indices]
    
    if not run_ids:
        return render_template('template.html',
                             runs=[],
                             sub_ids=[],
                             agent_names=[],
                             selected_run=None,
                             selected_sub_id='All',
                             selected_agent='All',
                             selected_log_dirs=selected_log_dirs,
                             available_log_dirs=available_log_dirs,
                             log_data={})
    
    # Load logs and collect metadata
    runs = {}
    all_sub_ids = set()
    all_agent_names = set()
    
    for idx in indices:
        log_data = load_log_by_file(idx['file_path'], idx['file_idx'])
        if log_data:
            runs[log_data['run_id']] = log_data
            
            # Only collect metadata from the selected run (or all if "All" selected)
            if selected_run == 'All' or log_data['run_id'] == selected_run:
                all_sub_ids.update(log_data['sub_id_keys'])
                all_agent_names.update(log_data['agent_names'])
    
    sub_ids = sorted(list(all_sub_ids))
    agent_names = sorted(list(all_agent_names))
    
    # Determine which run to display
    if selected_run == 'All' or selected_run not in run_ids:
        selected_run = run_ids[0] if run_ids else None
    
    # Apply filters
    filtered_data = filter_logs(runs, selected_run, selected_sub_id, selected_agent)
    
    return render_template('template.html',
                         runs=run_ids,
                         sub_ids=sub_ids,
                         agent_names=agent_names,
                         selected_run=selected_run,
                         selected_sub_id=selected_sub_id,
                         selected_agent=selected_agent,
                         selected_log_dirs=selected_log_dirs,
                         available_log_dirs=available_log_dirs,
                         log_data=filtered_data)


# ---------- API endpoints ----------
@app.route('/api/runs')
def api_runs():
    """API endpoint to get run list with pagination."""
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    selected_log_dirs = request.args.getlist('log_dirs')
    
    if selected_log_dirs and 'All' in selected_log_dirs:
        dirs_for_filter = None
    elif selected_log_dirs:
        dirs_for_filter = selected_log_dirs
    else:
        dirs_for_filter = []
    
    indices = get_run_indices(max_runs=None, selected_dirs=dirs_for_filter)
    
    total = len(indices)
    start_idx = (page - 1) * per_page
    end_idx = start_idx + per_page
    
    paginated_indices = indices[start_idx:end_idx]
    
    return jsonify({
        'runs': paginated_indices,
        'pagination': {
            'page': page,
            'per_page': per_page,
            'total': total,
            'total_pages': (total + per_page - 1) // per_page
        }
    })


@app.route('/api/run/<run_id>')
def api_run(run_id):
    """API endpoint to get a single run by ID."""
    indices = get_run_indices(max_runs=None)
    
    file_path = file_idx = None
    for idx in indices:
        if idx['id'] == run_id:
            file_path, file_idx = idx['file_path'], idx['file_idx']
            break
    
    if file_path is None:
        return jsonify({'error': 'Run not found'}), 404
    
    log_data = load_log_by_file(file_path, file_idx)
    if log_data is None:
        return jsonify({'error': 'Failed to load run'}), 500
    
    return jsonify(log_data)


@app.route('/api/run/<run_id>/sub/<sub_id>')
def api_run_sub(run_id, sub_id):
    """API endpoint to get a specific sub_id from a run."""
    indices = get_run_indices(max_runs=None)
    
    file_path = file_idx = None
    for idx in indices:
        if idx['id'] == run_id:
            file_path, file_idx = idx['file_path'], idx['file_idx']
            break
    
    if file_path is None:
        return jsonify({'error': 'Run not found'}), 404
    
    log_data = load_log_by_file(file_path, file_idx)
    if log_data is None:
        return jsonify({'error': 'Failed to load run'}), 500
    
    sub_ids = log_data.get('sub_ids', {})
    if sub_id not in sub_ids:
        return jsonify({'error': f'Sub ID {sub_id} not found'}), 404
    
    return jsonify({
        'run_id': run_id,
        'sub_id': sub_id,
        'items': sub_ids[sub_id],
        'agent_names': log_data.get('agent_names', []),
        'sub_id_keys': log_data.get('sub_id_keys', [])
    })


@app.route('/api/log-directories')
def api_log_directories():
    """API endpoint to get available log directories."""
    available_dirs = get_available_log_directories()
    return jsonify({
        'log_directories': available_dirs,
        'total': len(available_dirs)
    })


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5002)
