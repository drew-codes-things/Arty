'use strict';

const PICTURE_POLL_MS = 3000;
const PICTURE_ID = /^[A-Za-z0-9_-]{1,64}$/;
const PICTURE_WAITING_NOTES = { waiting: 'Waiting to draw…', drawing: 'Drawing…' };
const PICTURE_GONE_NOTE = 'This picture is no longer there.';
const PICTURE_STATUS_UNKNOWN = 'Arty can’t say right now whether it can make pictures.';
const PICTURE_NOT_FOUND = 404;

function isPictureBeingMade(picture) {
  return Object.hasOwn(PICTURE_WAITING_NOTES, picture.state);
}

function pictureFileName(description) {
  const words = String(description ?? '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40).replace(/-+$/, '');
  return `${words || 'picture'}.png`;
}

function createPictureCards({ request, scrollDown, wait }) {
  const figures = new Map();

  function button(words, onClick) {
    const element = document.createElement('button');
    element.setAttribute('type', 'button');
    element.className = 'picture-stop';
    element.textContent = words;
    element.addEventListener('click', onClick);
    return element;
  }

  function note(words) {
    const element = document.createElement('p');
    element.className = 'media-wait';
    element.setAttribute('role', 'status');
    element.textContent = words;
    return element;
  }

  async function answer(path, options) {
    const response = await request(path, options);
    if (response.ok) return response;
    throw Object.assign(new Error(`HTTP ${response.status}`), { status: response.status });
  }

  function showProgress(figure, picture) {
    if (figure.dataset.state === picture.state) return;
    figure.dataset.state = picture.state;
    if (!isPictureBeingMade(picture)) {
      figure.replaceChildren(note(picture.note || PICTURE_GONE_NOTE));
      return;
    }
    const stop = button('Stop drawing', async () => {
      stop.disabled = true;
      try {
        await answer(`/pictures/${picture.id}/stop`, { method: 'POST' });
        await look(figure, picture.id);
      } catch {
        stop.disabled = false;
      }
    });
    figure.replaceChildren(note(PICTURE_WAITING_NOTES[picture.state]), stop);
  }

  function showDone(figure, picture, address) {
    figure.dataset.state = picture.state;
    figure.dataset.address = address;
    const image = document.createElement('img');
    image.src = address;
    image.alt = picture.description;
    image.addEventListener('load', scrollDown);
    image.addEventListener('click', () => figure.classList.toggle('full'));
    const caption = document.createElement('figcaption');
    const madeBy = document.createElement('span');
    madeBy.textContent = picture.made_by;
    const save = document.createElement('a');
    save.href = address;
    save.download = pictureFileName(picture.description);
    save.textContent = 'Save picture';
    caption.append(madeBy, save);
    figure.replaceChildren(image, caption);
  }

  async function look(figure, id) {
    const picture = await (await answer(`/pictures/${id}`)).json();
    if (picture.state === 'done') showDone(figure, picture, URL.createObjectURL(await (await answer(`/pictures/${id}/image`)).blob()));
    else showProgress(figure, picture);
    return isPictureBeingMade(picture);
  }

  async function follow(figure, id) {
    if (figures.get(id) !== figure || figure.dataset.state === 'done') return;
    let goesOn = true;
    try {
      goesOn = await look(figure, id);
    } catch (error) {
      if (error.status === PICTURE_NOT_FOUND) {
        figure.replaceChildren(note(PICTURE_GONE_NOTE));
        return;
      }
    }
    if (goesOn) wait(() => follow(figure, id), PICTURE_POLL_MS);
  }

  return {
    show(picture, log) {
      if (!picture || !PICTURE_ID.test(String(picture.id ?? '')) || figures.has(picture.id)) return null;
      const figure = document.createElement('figure');
      figure.className = 'media picture';
      figures.set(picture.id, figure);
      showProgress(figure, { ...picture, state: 'waiting' });
      log.append(figure);
      scrollDown();
      follow(figure, picture.id);
      return figure;
    },
    forget() {
      for (const figure of figures.values()) if (figure.dataset.address) URL.revokeObjectURL(figure.dataset.address);
      figures.clear();
    },
    async status() {
      try {
        const { reason } = await (await answer('/pictures/status')).json();
        return reason || PICTURE_STATUS_UNKNOWN;
      } catch {
        return PICTURE_STATUS_UNKNOWN;
      }
    },
  };
}
