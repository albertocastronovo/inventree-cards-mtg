/**
 * "MtG: Add" page (/web/plugin/cards-mtg/add).
 *
 * Cards tab: type a card name (Scryfall autocomplete, fuzzy on Enter), pick the
 * printing from the gallery, pick the finish and add copies to the location.
 * Sealed tab: search the Cardmarket sealed catalogue and add products.
 */
import {
  ActionIcon,
  Alert,
  Anchor,
  Autocomplete,
  Badge,
  Box,
  Button,
  Card,
  Grid,
  Group,
  Image,
  Loader,
  NumberInput,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip
} from '@mantine/core';
import {
  IconBox,
  IconCards,
  IconExternalLink,
  IconPlus,
  IconRotate,
  IconSearch,
  IconTrash
} from '@tabler/icons-react';
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react';

import type { InvenTreePluginContext } from '@inventreedb/ui';

import {
  type LocationRef,
  type Printing,
  type PrintsResponse,
  type Registration,
  type SealedProduct,
  type Status,
  api,
  errorMessage,
  isCancel,
  paths,
  queryParam
} from './api';
import {
  FINISH_LABELS,
  InternalLink,
  LocationSelect,
  ManaCost,
  PriceTag,
  RARITY_COLORS,
  SetIcon,
  StatusBanner,
  formatPrice,
  notifyError,
  notifySuccess,
  useDebounced,
  useStatus,
  useStoredState
} from './components';

type Defaults = {
  location: LocationRef | null;
  condition: string;
  language: string;
  quantity: number;
};

type LogEntry = {
  key: number;
  time: string;
  registration: Registration;
  label: string;
};

type Shared = {
  ctx: InvenTreePluginContext;
  status: Status;
  defaults: Defaults;
  dark: boolean;
  onRegistered: (registration: Registration, label: string) => void;
};

// ---------------------------------------------------------------- settings bar

function SettingsBar({
  ctx,
  status,
  defaults,
  setDefaults
}: {
  ctx: InvenTreePluginContext;
  status: Status;
  defaults: Defaults;
  setDefaults: (fn: (old: Defaults) => Defaults) => void;
}) {
  return (
    <Paper
      withBorder
      p='sm'
      style={{
        position: 'sticky',
        top: 0,
        zIndex: 5,
        background: 'var(--mantine-color-body)'
      }}
    >
      <Group align='flex-end' gap='sm' wrap='wrap'>
        <LocationSelect
          ctx={ctx}
          label='Add to location'
          value={defaults.location}
          onChange={(location) => setDefaults((old) => ({ ...old, location }))}
          required
          w={360}
        />
        <Select
          label='Condition'
          data={status.choices.conditions.map((c) => ({ value: c.value, label: `${c.value} – ${c.label}` }))}
          value={defaults.condition}
          onChange={(condition) => condition && setDefaults((old) => ({ ...old, condition }))}
          allowDeselect={false}
          w={170}
        />
        <Select
          label='Language'
          data={status.choices.languages.map((c) => ({ value: c.value, label: `${c.value} – ${c.label}` }))}
          value={defaults.language}
          onChange={(language) => language && setDefaults((old) => ({ ...old, language }))}
          allowDeselect={false}
          searchable
          w={200}
        />
        <NumberInput
          label='Quantity'
          value={defaults.quantity}
          min={1}
          max={10000}
          allowDecimal={false}
          onChange={(value) =>
            setDefaults((old) => ({ ...old, quantity: Math.max(1, Number(value) || 1) }))
          }
          w={100}
        />
      </Group>
    </Paper>
  );
}

// ---------------------------------------------------------------- printing gallery

function PrintingTile({
  printing,
  selected,
  dark,
  onSelect
}: {
  printing: Printing;
  selected: boolean;
  dark: boolean;
  onSelect: () => void;
}) {
  const image = printing.images[0];
  const owned = Object.values(printing.owned).reduce((a, b) => a + b, 0);

  return (
    <Card
      withBorder
      padding={6}
      radius='md'
      onClick={onSelect}
      style={{
        cursor: 'pointer',
        outline: selected ? '3px solid var(--mantine-primary-color-filled)' : undefined
      }}
    >
      <Card.Section style={{ position: 'relative' }}>
        <Image
          src={image?.normal || image?.small}
          alt={printing.name}
          fallbackSrc='data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="244" height="340"><rect width="100%" height="100%" fill="%23ccc"/></svg>'
          style={{ aspectRatio: '488 / 680' }}
          loading='lazy'
        />
        {owned > 0 && (
          <Badge
            color='green'
            variant='filled'
            size='sm'
            style={{ position: 'absolute', top: 6, right: 6 }}
          >
            Owned {owned}
          </Badge>
        )}
      </Card.Section>
      <Stack gap={4} mt={6}>
        <Group gap={6} wrap='nowrap'>
          <SetIcon url={printing.set_icon} title={printing.set_name} dark={dark} />
          <Text size='xs' fw={600} truncate>
            {printing.set.toUpperCase()} #{printing.collector_number}
          </Text>
          <Text size='xs' c='dimmed'>
            {printing.released_at.slice(0, 4)}
          </Text>
        </Group>
        <Text size='xs' c='dimmed' truncate title={printing.set_name}>
          {printing.set_name}
        </Text>
        <Group gap={4}>
          {printing.finishes.map((finish) => (
            <PriceTag
              key={finish}
              price={printing.prices[finish]}
              label={finish === 'nonfoil' ? undefined : FINISH_LABELS[finish]}
            />
          ))}
        </Group>
      </Stack>
    </Card>
  );
}

// ---------------------------------------------------------------- detail pane

function PrintingDetail({
  ctx,
  status,
  defaults,
  dark,
  printing,
  onRegistered,
  onOwnedChange
}: Shared & {
  printing: Printing;
  onOwnedChange: (finish: string, quantity: number) => void;
}) {
  const [face, setFace] = useState(0);
  const [finish, setFinish] = useState(printing.finishes[0]);
  const [paid, setPaid] = useState<string | number>('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setFace(0);
    setPaid('');
    setFinish(printing.finishes[0]);
  }, [printing.id]);

  const image = printing.images[Math.min(face, printing.images.length - 1)];
  const location = defaults.location;

  const register = () => {
    if (!location) return;

    setBusy(true);

    api
      .registerCard(ctx, {
        scryfall_id: printing.id,
        finish,
        quantity: defaults.quantity,
        location: location.pk,
        condition: defaults.condition,
        language: defaults.language,
        purchase_price: paid === '' ? null : paid
      })
      .then((result) => {
        const label = `${printing.name} [${printing.set.toUpperCase()} #${printing.collector_number}]${
          finish === 'nonfoil' ? '' : ` (${FINISH_LABELS[finish]})`
        }`;
        onOwnedChange(finish, defaults.quantity);
        onRegistered(result, label);
      })
      .catch((err) => notifyError('Could not add the card', err))
      .finally(() => setBusy(false));
  };

  return (
    <Paper withBorder p='sm' radius='md'>
      <Stack gap='sm'>
        {/* Name, finish, price and the Add button first: they stay in view */}
        <Group justify='space-between' wrap='nowrap' align='flex-start'>
          <Title order={4}>{printing.name}</Title>
          <ManaCost cost={printing.mana_cost} />
        </Group>
        <Group gap={6}>
          <SetIcon url={printing.set_icon} title={printing.set_name} size={20} dark={dark} />
          <Text size='sm'>
            {printing.set_name} · #{printing.collector_number}
          </Text>
          <Badge size='xs' variant='dot' color={RARITY_COLORS[printing.rarity] || 'gray'}>
            {printing.rarity}
          </Badge>
        </Group>

        {printing.finishes.length > 1 ? (
          <SegmentedControl
            fullWidth
            value={finish}
            onChange={setFinish}
            data={printing.finishes.map((f) => ({
              value: f,
              label: `${FINISH_LABELS[f] || f} · ${formatPrice(printing.prices[f]?.value)}${
                printing.prices[f]?.fallback ? '*' : ''
              }`
            }))}
          />
        ) : (
          <Group gap='xs'>
            <Text size='sm'>{FINISH_LABELS[finish] || finish} only</Text>
            <PriceTag price={printing.prices[finish]} />
          </Group>
        )}

        {Object.keys(printing.owned).length > 0 && (
          <Text size='xs' c='green'>
            Already owned:{' '}
            {Object.entries(printing.owned)
              .map(([f, q]) => `${q} × ${FINISH_LABELS[f] || f}`)
              .join(', ')}
          </Text>
        )}

        <Group gap='xs' align='flex-end' wrap='nowrap'>
          <NumberInput
            label='Price paid / copy'
            placeholder='optional'
            value={paid}
            onChange={setPaid}
            min={0}
            decimalScale={2}
            prefix='€ '
            w={130}
          />
          <Button
            style={{ flex: 1 }}
            leftSection={<IconPlus size={18} />}
            disabled={!location || !status.permissions.can_register}
            loading={busy}
            onClick={register}
          >
            {location
              ? `Add ${defaults.quantity} × ${FINISH_LABELS[finish] || finish} (${defaults.condition}-${defaults.language})`
              : 'Choose a location first'}
          </Button>
        </Group>
        {location && (
          <Text size='xs' c='dimmed' mt={-8}>
            to {location.pathstring}
          </Text>
        )}

        <Box style={{ position: 'relative', width: 'min(100%, 300px)', margin: '0 auto' }}>
          <Image
            src={image?.large || image?.normal}
            alt={printing.name}
            radius='md'
            style={{ aspectRatio: '488 / 680' }}
          />
          {printing.images.length > 1 && (
            <Tooltip label='Show the other face' withArrow>
              <ActionIcon
                variant='filled'
                radius='xl'
                size='lg'
                style={{ position: 'absolute', bottom: 10, right: 10 }}
                onClick={() => setFace((f) => (f + 1) % printing.images.length)}
                aria-label='Flip'
              >
                <IconRotate size={18} />
              </ActionIcon>
            </Tooltip>
          )}
        </Box>

        <Text size='sm'>{printing.type_line}</Text>
        {printing.oracle_text && (
          <Text size='xs' c='dimmed' style={{ whiteSpace: 'pre-line' }}>
            {printing.oracle_text}
          </Text>
        )}
        <Group gap='xs'>
          {printing.artist && (
            <Text size='xs' c='dimmed'>
              Illus. {printing.artist}
            </Text>
          )}
          <Anchor href={printing.scryfall_uri} target='_blank' size='xs'>
            Scryfall <IconExternalLink size={10} />
          </Anchor>
          {printing.cardmarket_uri && (
            <Anchor href={printing.cardmarket_uri} target='_blank' size='xs'>
              Cardmarket <IconExternalLink size={10} />
            </Anchor>
          )}
        </Group>
      </Stack>
    </Paper>
  );
}

// ---------------------------------------------------------------- cards tab

function CardsTab(props: Shared) {
  const { ctx, dark } = props;

  const [name, setName] = useState('');
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [result, setResult] = useState<PrintsResponse | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [filter, setFilter] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const input = useRef<HTMLInputElement>(null);
  const optionSubmitted = useRef(false);
  // Name set by the page (the loaded card): do not offer it as a suggestion again
  const loadedName = useRef('');
  const query = useDebounced(name, 200);

  useEffect(() => {
    if (query.trim().length < 2 || query === loadedName.current) {
      setSuggestions([]);
      return;
    }

    const controller = new AbortController();

    api
      .autocomplete(ctx, query, controller.signal)
      .then((names) => {
        // A card was picked meanwhile: its name is not a new search
        if (query !== loadedName.current) setSuggestions(names);
      })
      .catch((err) => {
        if (!isCancel(err)) setSuggestions([]);
      });

    return () => controller.abort();
  }, [query]);

  const load = (cardName: string) => {
    loadedName.current = cardName;
    setSuggestions([]);
    setLoading(true);
    setError('');
    setFilter('');

    api
      .prints(ctx, cardName)
      .then((data) => {
        setResult(data);
        loadedName.current = data.name;
        setSuggestions([]);
        setName(data.name);
        setSelectedId(data.prints.length === 1 ? data.prints[0].id : null);
      })
      .catch((err) => {
        setResult(null);
        setError(errorMessage(err));
      })
      .finally(() => setLoading(false));
  };

  const search = (text: string) => {
    const value = text.trim();

    if (!value) return;

    const exact = suggestions.find((s) => s.toLowerCase() === value.toLowerCase());

    if (exact) {
      load(exact);
      return;
    }

    setLoading(true);

    api
      .fuzzy(ctx, value)
      .then((resolved) => {
        if (resolved) {
          load(resolved);
        } else {
          setLoading(false);
          setError(`No card found for "${value}"`);
        }
      })
      .catch((err) => {
        setLoading(false);
        setError(errorMessage(err));
      });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter') return;

    // Let the dropdown handle Enter on a highlighted option first
    optionSubmitted.current = false;
    const text = event.currentTarget.value;

    window.setTimeout(() => {
      if (!optionSubmitted.current) search(text);
    }, 0);
  };

  const prints = useMemo(() => {
    if (!result) return [];

    const words = filter.toLowerCase().split(/\s+/).filter(Boolean);

    if (words.length === 0) return result.prints;

    return result.prints.filter((p) => {
      const text = `${p.set} ${p.set_name} ${p.collector_number} ${p.released_at} ${p.artist} ${p.finishes.join(' ')}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
  }, [result, filter]);

  const selected = result?.prints.find((p) => p.id === selectedId) ?? null;

  const onOwnedChange = (finish: string, quantity: number) => {
    setResult((old) =>
      old
        ? {
            ...old,
            prints: old.prints.map((p) =>
              p.id === selectedId
                ? { ...p, owned: { ...p.owned, [finish]: (p.owned[finish] || 0) + quantity } }
                : p
            )
          }
        : old
    );
  };

  const onRegistered = (registration: Registration, label: string) => {
    props.onRegistered(registration, label);

    // Ready for the next card
    window.setTimeout(() => {
      input.current?.focus();
      input.current?.select();
    }, 50);
  };

  return (
    <Stack gap='sm'>
      <Group align='flex-end' gap='sm'>
        <Autocomplete
          ref={input}
          label='Card name'
          placeholder='Type a card name, then pick it or press Enter'
          leftSection={loading ? <Loader size={16} /> : <IconSearch size={16} />}
          data={suggestions}
          value={name}
          onChange={setName}
          onOptionSubmit={(value) => {
            optionSubmitted.current = true;
            load(value);
          }}
          onKeyDown={onKeyDown}
          filter={({ options }) => options}
          limit={20}
          autoFocus
          style={{ flex: 1, minWidth: 260 }}
          comboboxProps={{ withinPortal: true }}
        />
        <Button variant='light' onClick={() => search(name)} disabled={!name.trim()}>
          Search
        </Button>
      </Group>

      {error && (
        <Alert color='red' withCloseButton onClose={() => setError('')}>
          {error}
        </Alert>
      )}

      {result && (
        <Grid gap='md'>
          <Grid.Col span={{ base: 12, md: selected ? 8 : 12 }}>
            <Stack gap='xs'>
              <Group justify='space-between'>
                <Text size='sm' c='dimmed'>
                  {result.prints.length} printing{result.prints.length === 1 ? '' : 's'} of{' '}
                  <b>{result.name}</b>
                  {!result.prices_available && ' (no Cardmarket price data: prices are Scryfall trend)'}
                </Text>
                <TextInput
                  placeholder='Filter: set, number, year, artist, foil…'
                  size='xs'
                  value={filter}
                  onChange={(event) => setFilter(event.currentTarget.value)}
                  w={260}
                />
              </Group>
              <SimpleGrid cols={{ base: 2, xs: 3, sm: 4, lg: selected ? 4 : 6, xl: selected ? 5 : 7 }} spacing='xs'>
                {prints.map((p) => (
                  <PrintingTile
                    key={p.id}
                    printing={p}
                    selected={p.id === selectedId}
                    dark={dark}
                    onSelect={() => setSelectedId(p.id)}
                  />
                ))}
              </SimpleGrid>
            </Stack>
          </Grid.Col>
          {selected && (
            <Grid.Col span={{ base: 12, md: 4 }}>
              <Box style={{ position: 'sticky', top: 70 }}>
                <PrintingDetail
                  {...props}
                  printing={selected}
                  onRegistered={onRegistered}
                  onOwnedChange={onOwnedChange}
                />
              </Box>
            </Grid.Col>
          )}
        </Grid>
      )}
    </Stack>
  );
}

// ---------------------------------------------------------------- sealed tab

function SealedTab({ ctx, status, defaults, onRegistered }: Shared) {
  const [search, setSearch] = useState('');
  const [results, setResults] = useState<SealedProduct[]>([]);
  const [available, setAvailable] = useState(true);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<number | null>(null);
  const query = useDebounced(search, 300);

  useEffect(() => {
    if (query.trim().length < 2) {
      setResults([]);
      return;
    }

    const controller = new AbortController();
    setLoading(true);

    api
      .searchSealed(ctx, query, controller.signal)
      .then((data) => {
        setAvailable(data.available);
        setResults(data.results);
      })
      .catch((err) => notifyError('Search failed', err))
      .finally(() => setLoading(false));

    return () => controller.abort();
  }, [query]);

  const register = (product: SealedProduct) => {
    if (!defaults.location) return;

    setBusy(product.id_product);

    api
      .registerSealed(ctx, {
        id_product: product.id_product,
        quantity: defaults.quantity,
        location: defaults.location.pk
      })
      .then((result) => {
        setResults((old) =>
          old.map((p) =>
            p.id_product === product.id_product ? { ...p, owned: p.owned + defaults.quantity } : p
          )
        );
        onRegistered(result, product.name);
      })
      .catch((err) => notifyError('Could not add the product', err))
      .finally(() => setBusy(null));
  };

  return (
    <Stack gap='sm'>
      <TextInput
        label='Sealed product'
        placeholder='e.g. "eldraine draft booster", "commander deck", "booster box"'
        leftSection={loading ? <Loader size={16} /> : <IconSearch size={16} />}
        value={search}
        onChange={(event) => setSearch(event.currentTarget.value)}
        autoFocus
      />

      {!available && (
        <Alert color='yellow'>
          The Cardmarket product catalogue has not been downloaded yet, so sealed products cannot be
          searched.
        </Alert>
      )}

      {results.length > 0 && (
        <Table striped highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Product</Table.Th>
              <Table.Th>Type</Table.Th>
              <Table.Th ta='right'>Price</Table.Th>
              <Table.Th ta='right'>Owned</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {results.map((product) => (
              <Table.Tr key={product.id_product}>
                <Table.Td>
                  <Anchor href={product.url} target='_blank' size='sm'>
                    {product.name}
                  </Anchor>
                </Table.Td>
                <Table.Td>
                  <Text size='sm' c='dimmed'>
                    {product.category_name}
                  </Text>
                </Table.Td>
                <Table.Td ta='right'>
                  <PriceTag price={product.price} />
                </Table.Td>
                <Table.Td ta='right'>{product.owned || ''}</Table.Td>
                <Table.Td ta='right'>
                  <Button
                    size='xs'
                    leftSection={<IconPlus size={14} />}
                    disabled={!defaults.location || !status.permissions.can_register}
                    loading={busy === product.id_product}
                    onClick={() => register(product)}
                  >
                    Add {defaults.quantity}
                  </Button>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Stack>
  );
}

// ---------------------------------------------------------------- session log

function SessionLog({
  ctx,
  entries,
  onClear
}: {
  ctx: InvenTreePluginContext;
  entries: LogEntry[];
  onClear: () => void;
}) {
  if (entries.length === 0) return null;

  const total = entries.reduce(
    (sum, e) => sum + Number.parseFloat(e.registration.price?.value || '0') * e.registration.stock_item.quantity,
    0
  );

  return (
    <Paper withBorder p='sm' radius='md'>
      <Group justify='space-between' mb='xs'>
        <Title order={5}>Added in this session</Title>
        <Group gap='xs'>
          <Text size='xs' c='dimmed'>
            {entries.length} entr{entries.length === 1 ? 'y' : 'ies'}
          </Text>
          <Tooltip label='Clear the list (the stock is kept)' withArrow>
            <ActionIcon variant='subtle' color='gray' onClick={onClear} aria-label='Clear'>
              <IconTrash size={16} />
            </ActionIcon>
          </Tooltip>
        </Group>
      </Group>
      <Table verticalSpacing={2}>
        <Table.Tbody>
          {entries.map((entry) => {
            const r = entry.registration;
            return (
              <Table.Tr key={entry.key}>
                <Table.Td>
                  <Text size='xs' c='dimmed'>
                    {entry.time}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <InternalLink ctx={ctx} to={paths.part(r.part.pk)}>
                    {entry.label}
                  </InternalLink>
                  {r.created_part && (
                    <Badge size='xs' ml={6} variant='light'>
                      new part
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size='sm'>{r.stock_item.batch}</Text>
                </Table.Td>
                <Table.Td>
                  <InternalLink ctx={ctx} to={paths.location(r.stock_item.location.pk)}>
                    {r.stock_item.location.pathstring}
                  </InternalLink>
                </Table.Td>
                <Table.Td ta='right'>
                  <InternalLink ctx={ctx} to={paths.stockItem(r.stock_item.pk)}>
                    now {r.stock_item.quantity}
                  </InternalLink>
                </Table.Td>
                <Table.Td ta='right'>
                  <Text size='sm'>{formatPrice(r.price?.value)}</Text>
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
      {total > 0 && (
        <Text size='xs' c='dimmed' ta='right' mt={4}>
          Value of the last additions: {formatPrice(total)}
        </Text>
      )}
    </Paper>
  );
}

// ---------------------------------------------------------------- page

function AddCardsPage({ ctx }: { ctx: InvenTreePluginContext }) {
  const { status, error, reload } = useStatus(ctx);
  const [stored, setStored] = useStoredState<Defaults | null>('add-defaults', null);
  const [tab, setTab] = useStoredState<string>('add-tab', 'cards');
  const [log, setLog] = useState<LogEntry[]>([]);
  const dark = ctx.colorScheme === 'dark';

  // ?location=<pk> (e.g. from the location panel) wins over the stored location
  useEffect(() => {
    const pk = queryParam('location');

    if (pk) {
      api
        .location(ctx, pk)
        .then((location) =>
          setStored((old) => ({ ...(old ?? fallbackDefaults(status)), location }))
        )
        .catch(() => undefined);
    }
  }, []);

  if (error) {
    return <Alert color='red' title='MtG Cards'>{error}</Alert>;
  }

  if (!status) {
    return <Loader />;
  }

  const defaults: Defaults = stored ?? fallbackDefaults(status);
  const setDefaults = (fn: (old: Defaults) => Defaults) =>
    setStored((old) => fn(old ?? fallbackDefaults(status)));

  const onRegistered = (registration: Registration, label: string) => {
    const quantity = defaults.quantity;

    notifySuccess(
      `Added ${quantity} × ${label}`,
      `${registration.stock_item.batch} in ${registration.stock_item.location.pathstring}` +
        (registration.price ? ` · ${formatPrice(registration.price.value)} each` : '')
    );

    setLog((old) =>
      [
        { key: Date.now(), time: new Date().toLocaleTimeString(), registration, label },
        ...old
      ].slice(0, 100)
    );
  };

  const shared: Shared = { ctx, status, defaults, dark, onRegistered };

  return (
    <Stack gap='sm'>
      <Group justify='space-between'>
        <Title order={3}>Add Magic: The Gathering cards</Title>
        <InternalLink ctx={ctx} to={paths.move({ to: defaults.location?.pk })}>
          Move cards…
        </InternalLink>
      </Group>

      {!status.permissions.can_register && (
        <Alert color='orange'>
          You need the "Part: add" and "Stock: add" permissions to add cards.
        </Alert>
      )}

      <StatusBanner ctx={ctx} status={status} onChanged={reload} />

      <SettingsBar ctx={ctx} status={status} defaults={defaults} setDefaults={setDefaults} />

      <Tabs value={tab} onChange={(value) => setTab(value || 'cards')} keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value='cards' leftSection={<IconCards size={16} />}>
            Cards
          </Tabs.Tab>
          <Tabs.Tab value='sealed' leftSection={<IconBox size={16} />}>
            Sealed products
          </Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value='cards' pt='sm'>
          <CardsTab {...shared} />
        </Tabs.Panel>
        <Tabs.Panel value='sealed' pt='sm'>
          <SealedTab {...shared} />
        </Tabs.Panel>
      </Tabs>

      <SessionLog ctx={ctx} entries={log} onClear={() => setLog([])} />

      <Text size='xs' c='dimmed'>
        Card data and images: Scryfall. Prices: Cardmarket {status.prices.metric_label || status.prices.metric}
        {status.prices.created_at ? ` (price guide of ${new Date(status.prices.created_at).toLocaleString()})` : ''}.
        A * marks a fallback price.
      </Text>
    </Stack>
  );
}

function fallbackDefaults(status: Status | null): Defaults {
  return {
    location: status?.defaults.location ?? null,
    condition: status?.defaults.condition || 'NM',
    language: status?.defaults.language || 'EN',
    quantity: 1
  };
}

/**
 * Called by InvenTree to render the page.
 */
export function RenderAddPage(context: InvenTreePluginContext) {
  return <AddCardsPage ctx={context} />;
}
