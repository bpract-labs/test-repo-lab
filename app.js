(function (root) {
  function addTask(tasks, text) {
    var clean = String(text == null ? '' : text).trim();
    if (!clean) return tasks;
    return tasks.concat([{ id: Date.now() + '-' + tasks.length, text: clean, done: false }]);
  }

  function toggleTask(tasks, id) {
    return tasks.map(function (t) {
      return t.id === id ? { id: t.id, text: t.text, done: !t.done } : t;
    });
  }

  function deleteTask(tasks, id) {
    return tasks.filter(function (t) { return t.id !== id; });
  }

  var KEY = 'todo-tasks-v1';

  function parseTasks(raw) {
    var data;
    try { data = JSON.parse(raw); } catch (e) { return []; }
    if (!Array.isArray(data)) return [];
    return data.filter(function (t) {
      return t && typeof t.id === 'string' && typeof t.text === 'string' && typeof t.done === 'boolean';
    }).map(function (t) { return { id: t.id, text: t.text, done: t.done }; });
  }

  function serializeTasks(tasks) {
    return JSON.stringify(tasks);
  }

  var api = {
    addTask: addTask, toggleTask: toggleTask, deleteTask: deleteTask,
    parseTasks: parseTasks, serializeTasks: serializeTasks, STORAGE_KEY: KEY
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document === 'undefined') return;

  var tasks = [];
  try { tasks = parseTasks(root.localStorage.getItem(KEY)); } catch (e) {
    if (root.console) console.warn('Could not read saved tasks', e);
  }

  function save() {
    try { root.localStorage.setItem(KEY, serializeTasks(tasks)); } catch (e) {
      if (root.console) console.warn('Could not save tasks', e);
    }
  }

  var form = document.getElementById('add-form');
  var input = document.getElementById('task-input');
  var list = document.getElementById('task-list');
  var note = document.getElementById('empty-note');

  function render() {
    list.textContent = '';
    tasks.forEach(function (t) {
      var li = document.createElement('li');
      var box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = t.done;
      box.setAttribute('aria-label', 'Done: ' + t.text);
      box.addEventListener('change', function () {
        tasks = toggleTask(tasks, t.id);
        render();
      });
      var span = document.createElement('span');
      span.textContent = t.text;
      if (t.done) li.className = 'done';
      li.appendChild(box);
      li.appendChild(span);
      var del = document.createElement('button');
      del.type = 'button';
      del.className = 'delete';
      del.textContent = 'Delete';
      del.setAttribute('aria-label', 'Delete: ' + t.text);
      del.addEventListener('click', function () {
        tasks = deleteTask(tasks, t.id);
        render();
      });
      li.appendChild(del);
      list.appendChild(li);
    });
    note.hidden = tasks.length > 0;
    save();
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    tasks = addTask(tasks, input.value);
    input.value = '';
    render();
    input.focus();
  });
  render();
})(this);
