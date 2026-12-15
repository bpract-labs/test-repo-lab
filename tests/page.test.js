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
