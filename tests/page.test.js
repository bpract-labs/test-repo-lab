const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const html = fs.readFileSync(path.join(__dirname, '..', 'index.html'), 'utf8');

test('page fits a phone screen', () => {
  assert.match(html, /<meta name="viewport" content="width=device-width/);
});

test('page has a title, input, Add button and empty note', () => {
  assert.match(html, /<h1[^>]*>[^<]+<\/h1>/);
  assert.match(html, /<input id="task-input"/);
  assert.match(html, /<button[^>]*>Add<\/button>/);
  assert.match(html, /<p id="empty-note">No tasks yet\.<\/p>/);
});

test('page loads the app script', () => {
  assert.match(html, /<script src="app\.js"><\/script>/);
});

test('addTask adds a trimmed task and ignores empty ones', () => {
  const { addTask } = require('../app.js');
  const one = addTask([], '  Buy milk  ');
  assert.equal(one.length, 1);
  assert.equal(one[0].text, 'Buy milk');
  assert.equal(one[0].done, false);
  assert.equal(addTask(one, '   ').length, 1);
  assert.equal(addTask(one, '').length, 1);
});

test('toggleTask flips done on the matching task only, and back', () => {
  const { addTask, toggleTask } = require('../app.js');
  let t = addTask(addTask([], 'a'), 'b');
  const on = toggleTask(t, t[0].id);
  assert.equal(on[0].done, true);
  assert.equal(on[1].done, false);
  assert.equal(toggleTask(on, t[0].id)[0].done, false);
});

test('deleteTask removes the matching task only', () => {
  const { addTask, deleteTask } = require('../app.js');
  const t = addTask(addTask(addTask([], 'a'), 'b'), 'c');
  const r = deleteTask(t, t[1].id);
  assert.deepEqual(r.map((x) => x.text), ['a', 'c']);
  assert.equal(deleteTask(t, 'nope').length, 3);
});

test('tasks survive a save and load round trip', () => {
  const { addTask, toggleTask, parseTasks, serializeTasks } = require('../app.js');
  let t = addTask(addTask([], 'a'), 'b');
  t = toggleTask(t, t[0].id);
  assert.deepEqual(parseTasks(serializeTasks(t)), t);
});

test('parseTasks returns an empty list for missing or broken data', () => {
  const { parseTasks } = require('../app.js');
  assert.deepEqual(parseTasks(null), []);
  assert.deepEqual(parseTasks('{oops'), []);
  assert.deepEqual(parseTasks('{"a":1}'), []);
  assert.deepEqual(parseTasks('[{"id":1},{"id":"x","text":"ok","done":true}]'), [{ id: 'x', text: 'ok', done: true }]);
});

test('styles keep buttons easy to tap and text readable on a phone', () => {
  const css = fs.readFileSync(path.join(__dirname, '..', 'style.css'), 'utf8');
  assert.match(css, /\.delete\s*\{[^}]*min-height:\s*44px/);
  assert.match(css, /#add-button\s*\{[^}]*min-height:\s*48px/);
  assert.match(css, /body\s*\{[^}]*font-size:\s*1\.125rem/);
});
