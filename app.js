(function (root) {
  function addTask(tasks, text) {
    var clean = String(text == null ? '' : text).trim();
    if (!clean) return tasks;
    return tasks.concat([{ id: Date.now() + '-' + tasks.length, text: clean, done: false }]);
  }

  var api = { addTask: addTask };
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
      li.textContent = t.text;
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
