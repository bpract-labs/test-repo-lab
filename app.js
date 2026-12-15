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

  var api = { addTask: addTask, toggleTask: toggleTask, deleteTask: deleteTask };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document === 'undefined') return;

  var tasks = [];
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
